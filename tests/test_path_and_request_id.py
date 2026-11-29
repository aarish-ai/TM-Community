import re
import uuid
from pathlib import Path
from unittest.mock import patch, MagicMock
import pytest

from truth_mirror.credibility import CredibilityRegistry
from app import create_app, _guest_semaphore

UUID4_PATTERN = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.IGNORECASE)


@pytest.fixture(autouse=True)
def reset_semaphore():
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
def app(tmp_path):
    db_file = str(tmp_path / "test_path_req.db")
    app = create_app(
        db_path=db_file,
        test_config={"TESTING": True, "RATELIMIT_ENABLED": False},
    )
    return app


@pytest.fixture
def client(app):
    return app.test_client()


# ============================================================================
# H-09: Path Traversal Sandboxing for CredibilityRegistry
# ============================================================================

def test_credibility_registry_rejects_path_traversal():
    """H-09: Passing traversal paths outside the project root must raise ValueError."""
    traversal_paths = [
        "../../../../etc/passwd",
        "../truth_mirror.db",
        "../../windows/system32/calc.exe",
        str(Path(__file__).parent.parent.parent / "outside_secret.json"),
    ]

    for bad_path in traversal_paths:
        with pytest.raises(ValueError, match="Path traversal detected"):
            CredibilityRegistry.load(bad_path)


def test_credibility_registry_accepts_valid_internal_path():
    """H-09: Passing valid relative or absolute paths inside repo succeeds."""
    rel_path = "truth_mirror/credibility_registry.json"
    registry = CredibilityRegistry.load(rel_path)
    assert registry is not None
    assert "official" in registry.source_type_defaults


# ============================================================================
# M-02: Strict Request ID Format in API
# ============================================================================

def test_verify_rejects_malicious_request_id_and_replaces_with_uuid(app):
    """M-02: Non-UUID4 request_ids in /api/verify are replaced with clean UUID4."""
    client = app.test_client()
    token = app.session_store.create_session("auth@truthmirror.ai")

    malicious_ids = [
        "../../etc/passwd",
        "'; DROP TABLE users; --",
        "<script>alert(1)</script>",
        "not-a-valid-uuid",
        "12345",
    ]

    for bad_id in malicious_ids:
        with patch("app._executor.submit") as mock_submit:
            mock_fut = MagicMock()
            mock_submit.return_value = mock_fut
            resp = client.post(
                "/api/verify",
                headers={"Authorization": f"Bearer {token}"},
                json={"claim": "Test claim with bad request_id", "request_id": bad_id},
            )

        assert resp.status_code == 202
        data = resp.get_json()
        assigned_id = data.get("request_id")
        assert assigned_id != bad_id
        assert UUID4_PATTERN.match(assigned_id) is not None


def test_verify_accepts_valid_uuid_request_id(app):
    """M-02: Valid UUID4 request_id is preserved in /api/verify."""
    client = app.test_client()
    token = app.session_store.create_session("auth@truthmirror.ai")

    valid_id = str(uuid.uuid4())
    with patch("app._executor.submit") as mock_submit:
        mock_fut = MagicMock()
        mock_submit.return_value = mock_fut
        resp = client.post(
            "/api/verify",
            headers={"Authorization": f"Bearer {token}"},
            json={"claim": "Test claim with valid uuid", "request_id": valid_id},
        )

    assert resp.status_code == 202
    data = resp.get_json()
    assert data.get("request_id") == valid_id


def test_guest_verify_replaces_malicious_request_id_with_uuid(app):
    """M-02: Non-UUID4 request_ids in /api/guest-verify are replaced with clean UUID4."""
    client = app.test_client()

    with patch("app._executor.submit") as mock_submit:
        mock_fut = MagicMock()
        mock_submit.return_value = mock_fut
        resp = client.post(
            "/api/guest-verify",
            json={"claim": "Guest claim with bad id", "request_id": "../../escape/id"},
        )

    assert resp.status_code == 202
    data = resp.get_json()
    assigned_id = data.get("request_id")
    assert assigned_id != "../../escape/id"
    assert UUID4_PATTERN.match(assigned_id) is not None


def test_status_by_id_endpoint_validates_uuid(app):
    """M-02: /api/status/<request_id> returns 400 for non-UUID4 format and 200 for valid UUID4."""
    client = app.test_client()
    token = app.session_store.create_session("auth@truthmirror.ai")

    # Invalid request_ids -> 400
    invalid_ids = ["not-a-uuid", "12345", "drop-table-sql", "etc/passwd", "..%2F..%2Fetc"]
    for bad_id in invalid_ids:
        resp = client.get(
            f"/api/status/{bad_id}",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 400
        data = resp.get_json()
        assert data.get("error") == "Invalid request_id format"

    # Valid UUID4 -> 200
    good_id = str(uuid.uuid4())
    resp_good = client.get(
        f"/api/status/{good_id}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp_good.status_code == 200
