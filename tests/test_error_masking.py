import sqlite3
from unittest.mock import MagicMock, patch
import pytest

from app import create_app, _handle_pipeline_result
from truth_mirror.models import EvidenceItem
from truth_mirror.pipeline_status import get_status, clear_status
from truth_mirror.geo_synthesizer import GeopoliticalSynthesizer


@pytest.fixture
def app(tmp_path):
    db_file = str(tmp_path / "test_masking.db")
    app = create_app(
        db_path=db_file,
        test_config={"TESTING": True, "RATELIMIT_ENABLED": False},
    )
    return app


@pytest.fixture
def client(app):
    return app.test_client()


def test_handle_pipeline_result_masks_internal_exceptions(app):
    """C-08, M-16: Background pipeline errors must never leak exception details to client."""
    request_id = "test-error-mask-req-1"
    mock_fut = MagicMock()
    mock_fut.result.side_effect = RuntimeError("Sensitive internal stack: DB connection failed at /secret/path")

    with app.app_context():
        _handle_pipeline_result(
            fut=mock_fut,
            request_id=request_id,
            pipeline_inst=MagicMock(),
            claim="Test claim with failure",
            start_time=1.0,
            user_identifier="test_user",
        )

    res = get_status(request_id).get("result", {})
    clear_status(request_id)

    assert "result" in get_status(request_id) or res
    # Ensure sensitive error strings and exception names are masked
    raw_details = str(res.get("details", ""))
    full_reasoning = str(res.get("verdict_data", {}).get("full_reasoning", ""))
    error_msg = str(res.get("error", ""))

    sensitive_patterns = ["Sensitive internal stack", "RuntimeError", "/secret/path", "Traceback", 'File "']
    for pattern in sensitive_patterns:
        assert pattern not in raw_details
        assert pattern not in full_reasoning
        assert pattern not in error_msg

    assert "unexpected error occurred" in res.get("error", "").lower() or "internal server error" in res.get("error", "").lower()
    assert "unexpected error occurred" in res.get("details", "").lower()


def test_start_verification_masks_exception_in_api(app):
    """C-08: If starting verification fails, response details must not leak raw exception."""
    client = app.test_client()
    token = app.session_store.create_session("auth@truthmirror.ai")

    with patch("app._executor.submit", side_effect=Exception("Database pool exhausted: secret_db_host:5432")):
        resp = client.post(
            "/api/verify",
            headers={"Authorization": f"Bearer {token}"},
            json={"claim": "Test claim for start failure"},
        )

    assert resp.status_code == 500
    data = resp.get_json()
    assert "secret_db_host" not in str(data)
    assert "Database pool exhausted" not in str(data)
    assert "unexpected error occurred" in data.get("details", "").lower() or "failed to start analysis" in data.get("error", "").lower()


def test_cached_claims_masks_database_exception(app):
    """C-08: /api/cached-claims error response must not leak raw database exceptions."""
    client = app.test_client()

    with patch("app.EvidenceCache.get_active_results", side_effect=sqlite3.OperationalError("disk I/O error at /var/lib/data.db")):
        resp = client.get("/api/cached-claims")

    assert resp.status_code == 500
    data = resp.get_json()
    assert "disk I/O error" not in str(data)
    assert "/var/lib/data.db" not in str(data)
    assert "OperationalError" not in str(data)
    assert "error" in data


def test_geo_synthesizer_failure_masks_internal_error():
    """M-16: When synthesis completely fails, verdict_reasoning must not leak raw exception."""
    mock_client = MagicMock()
    mock_client.models.generate_content.side_effect = ValueError("Gemini key error: key_secret_xyz123")

    synthesizer = GeopoliticalSynthesizer()
    synthesizer.client = mock_client

    with patch("time.sleep", return_value=None), \
         patch("truth_mirror.geo_synthesizer.genai.Client", return_value=mock_client), \
         patch("openai.OpenAI", side_effect=ValueError("OpenRouter secret failure: secret_token_456")), \
         patch.dict("os.environ", {"OPENROUTER_API_KEY": "valid-test-key"}):
        result = synthesizer.synthesize(
            claim="Test claim",
            claim_subtype="Border Dispute",
            involved_parties="Party A, Party B",
            evidence_by_perspective="Western: Claim X",
        )

    assert result is not None
    assert "key_secret_xyz123" not in result.verdict_reasoning
    assert "secret_token_456" not in result.verdict_reasoning
    assert "ValueError" not in result.verdict_reasoning
    assert "Synthesis failed due to API or parsing error:" not in result.verdict_reasoning
    assert result.verdict_reasoning == "Synthesis could not be completed due to upstream provider errors. Please try again."
