import threading
import time
import pytest
from unittest.mock import patch, MagicMock

from truth_mirror.retrieval_news import EXTRACTION_CACHE, ThreadSafeLRUCache
import app


def test_extraction_cache_operations():
    cache = ThreadSafeLRUCache(maxsize=10)
    cache["http://example.com/1"] = "Article 1"
    
    # in operator
    assert "http://example.com/1" in cache
    assert "http://example.com/2" not in cache
    
    # bracket access
    assert cache["http://example.com/1"] == "Article 1"
    with pytest.raises(KeyError):
        _ = cache["http://example.com/nonexistent"]
        
    # .get access
    assert cache.get("http://example.com/1") == "Article 1"
    assert cache.get("http://example.com/2") is None
    assert cache.get("http://example.com/2", "default") == "default"


def test_extraction_cache_bounded_eviction():
    cache = ThreadSafeLRUCache(maxsize=3)
    cache["u1"] = "text1"
    cache["u2"] = "text2"
    cache["u3"] = "text3"
    
    # Access u1 to mark it recently used
    _ = cache["u1"]
    
    # Adding 4th item should evict u2 (the least recently used)
    cache["u4"] = "text4"
    assert "u2" not in cache
    assert "u1" in cache
    assert "u3" in cache
    assert "u4" in cache
    
    # Adding 5th item should evict u3
    cache["u5"] = "text5"
    assert "u3" not in cache
    assert "u1" in cache
    assert "u4" in cache
    assert "u5" in cache


def test_extraction_cache_concurrent_access():
    cache = EXTRACTION_CACHE
    num_threads = 20
    ops_per_thread = 50
    exceptions = []

    def worker(tid: int):
        try:
            for i in range(ops_per_thread):
                key = f"http://news.example.com/{tid}/{i}"
                cache[key] = f"content_{tid}_{i}"
                _ = cache.get(key)
                _ = key in cache
                if i > 0:
                    prev_key = f"http://news.example.com/{tid}/{i-1}"
                    _ = cache.get(prev_key)
        except Exception as e:
            exceptions.append(e)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(num_threads)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert len(exceptions) == 0, f"Concurrent access generated exceptions: {exceptions}"


def test_resend_lock_acquired_during_send_verification_email(monkeypatch):
    assert hasattr(app, "_resend_lock"), "app must define _resend_lock"
    
    monkeypatch.setattr(app, "RESEND_API_KEY", "re_test_key_123")
    
    lock_was_held = []
    
    mock_resend = MagicMock()
    def fake_send(params):
        # Verify that during send, _resend_lock is locked
        lock_was_held.append(app._resend_lock.locked())
        return {"id": "msg_123"}
        
    mock_resend.Emails.send = fake_send
    
    with patch.dict("sys.modules", {"resend": mock_resend}):
        success = app.send_verification_email("user@example.com", "123456")
        assert success is True
        assert len(lock_was_held) == 1
        assert lock_was_held[0] is True, "send_verification_email must acquire _resend_lock while sending"
