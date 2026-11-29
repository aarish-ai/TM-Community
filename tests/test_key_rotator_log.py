import logging
from truth_mirror import key_rotator

def test_key_rotator_does_not_log_key_prefix(caplog):
    caplog.set_level(logging.INFO)
    with key_rotator._lock:
        key_rotator._gemini_keys = ["AIzaSyMOCK_KEY_ALPHA", "AIzaSyMOCK_KEY_BETA"]
        import itertools
        key_rotator._gemini_key_cycle = itertools.cycle(key_rotator._gemini_keys)
        key_rotator._current_key = next(key_rotator._gemini_key_cycle)
        
    key_rotator.rotate_gemini_key()
    
    rotator_logs = [record.message for record in caplog.records if "[KeyRotator]" in record.message]
    assert len(rotator_logs) > 0, "No KeyRotator logs were captured"
    for msg in rotator_logs:
        assert "Switched to new Gemini API Key:" not in msg, f"Old vulnerable log format detected: {msg}"
        assert "AIza" not in msg, f"Key prefix leaked in log: {msg}"
        assert "MOCK" not in msg, f"Key fragment leaked in log: {msg}"
        assert "Rotated to Gemini API Key" in msg, f"Expected safe rotation message: {msg}"
