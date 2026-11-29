import pytest
from unittest.mock import patch, MagicMock
from truth_mirror.ranking import _recency_score
from truth_mirror.db import get_db
import truth_mirror.auth_service as auth_service
from truth_mirror.retrieval import EvidenceRetriever, RetrievalConfig
from truth_mirror.models import EvidenceItem


def test_recency_score_timezone_handling():
    # ISO date containing UTC 'Z' timezone
    score_utc = _recency_score("2026-11-10T14:30:00Z")
    assert isinstance(score_utc, float)
    assert 0.0 <= score_utc <= 1.0

    # ISO date containing offset
    score_offset = _recency_score("2026-11-10T14:30:00+02:00")
    assert isinstance(score_offset, float)
    assert 0.0 <= score_offset <= 1.0

    # Naive ISO date
    score_naive = _recency_score("2026-11-10 14:30:00")
    assert isinstance(score_naive, float)
    assert 0.0 <= score_naive <= 1.0

    # Invalid string returns default 0.45
    score_invalid = _recency_score("invalid date")
    assert score_invalid == 0.45


def test_email_length_check_rejects_over_254_chars(tmp_path):
    conn = get_db(str(tmp_path / "auth_test.db"))
    try:
        long_email = "a" * 245 + "@example.com"  # 257 chars > 254
        assert len(long_email) > 254

        mock_regex = MagicMock()
        with patch("truth_mirror.auth_service.EMAIL_REGEX", mock_regex):
            # register_user
            res_reg = auth_service.register_user(conn, long_email, "password123")
            assert res_reg == {"success": False, "error": "Invalid email address"}
            assert not mock_regex.match.called, "EMAIL_REGEX.match should not be called when email > 254 chars"

            # request_email_verification
            assert hasattr(auth_service, "request_email_verification"), "auth_service should have request_email_verification"
            res_req = auth_service.request_email_verification(conn, long_email)
            assert res_req == {"success": False, "error": "Invalid email address"}

            # authenticate_user
            res_auth = auth_service.authenticate_user(conn, long_email, "password123")
            assert res_auth["success"] is False
    finally:
        conn.close()


def test_evidence_deduplication_uses_sha256(tmp_path):
    retriever = EvidenceRetriever(cache_path=str(tmp_path / "cache.json"))
    
    # Evidence items without url_or_id so fallback hash is used
    items = [
        EvidenceItem(
            source_title="Test Source 1",
            source_type="journalism",
            publisher="Test Publisher",
            date="2026-11-10",
            excerpt="This is a test excerpt for hashing",
            stance="supports",
            url_or_id="",
        ),
        EvidenceItem(
            source_title="Test Source 1",
            source_type="journalism",
            publisher="Test Publisher",
            date="2026-11-10",
            excerpt="This is a test excerpt for hashing",
            stance="supports",
            url_or_id="",
        ),
    ]

    with patch("hashlib.sha256", wraps=__import__("hashlib").sha256) as mock_sha256, \
         patch("hashlib.md5") as mock_md5:
        deduped = retriever._dedupe(items)
        assert len(deduped) == 1
        assert mock_sha256.called, "Evidence deduplication should use hashlib.sha256"
        assert not mock_md5.called, "Evidence deduplication should NOT use hashlib.md5"
