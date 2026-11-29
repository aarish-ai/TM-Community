import logging
from unittest.mock import patch
import pytest

import app
from app import send_verification_email


def test_verification_code_not_logged_in_plaintext(caplog):
    """C-10: Plaintext verification codes must never be emitted to logs or console."""
    caplog.set_level(logging.DEBUG)

    with patch.object(app, "RESEND_API_KEY", ""):
        success = send_verification_email("user@example.com", "987654")

    assert success is True
    # Verify that the plaintext verification code is NEVER present in logs
    assert "987654" not in caplog.text

    # Verify that the sanitized email suppression warning is logged
    assert "RESEND_API_KEY not configured. Verification email suppressed for use***" in caplog.text
