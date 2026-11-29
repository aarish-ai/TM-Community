import logging
from unittest.mock import patch, MagicMock
from truth_mirror.groq_router import call_groq_with_key_rotation

def test_groq_router_does_not_log_raw_response_text(caplog):
    caplog.set_level(logging.WARNING)
    mock_resp = MagicMock()
    mock_resp.status_code = 400
    mock_resp.text = "SENSITIVE_LEAKED_SECRET_HEADER_VALUE_OR_TOKEN"
    mock_resp.headers = {}
    
    payload = {
        "model": "gpt-oss-120b",
        "messages": [{"role": "user", "content": "test prompt"}]
    }
    
    with patch("requests.Session.post", return_value=mock_resp):
        with patch("truth_mirror.groq_router.get_groq_keys", return_value=["gsk_mock_test_key_1"]):
            call_groq_with_key_rotation(payload)
        
    for record in caplog.records:
        assert "SENSITIVE_LEAKED_SECRET_HEADER_VALUE_OR_TOKEN" not in record.message
