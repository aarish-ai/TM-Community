import html
import os
import pytest
from app import create_app, WHATSAPP_NUMBER


@pytest.fixture
def app_instance():
    app = create_app(test_config={"TESTING": True})
    return app


@pytest.fixture
def client(app_instance):
    return app_instance.test_client()


def test_standard_security_headers_present(client):
    res = client.get("/")
    assert res.headers.get("X-Content-Type-Options") == "nosniff"
    assert res.headers.get("X-Frame-Options") == "DENY"
    assert res.headers.get("Referrer-Policy") == "strict-origin-when-cross-origin"
    csp = res.headers.get("Content-Security-Policy", "")
    assert "default-src 'self'" in csp


def test_hsts_header_in_production(client, monkeypatch):
    # When PRODUCTION is 1 or true
    monkeypatch.setenv("PRODUCTION", "1")
    res = client.get("/")
    hsts = res.headers.get("Strict-Transport-Security", "")
    assert "max-age=31536000; includeSubDomains" in hsts

    # When PRODUCTION is true
    monkeypatch.setenv("PRODUCTION", "true")
    res = client.get("/")
    hsts = res.headers.get("Strict-Transport-Security", "")
    assert "max-age=31536000; includeSubDomains" in hsts

    # When PRODUCTION is not set or false, HSTS should not be present
    monkeypatch.delenv("PRODUCTION", raising=False)
    res = client.get("/")
    assert "Strict-Transport-Security" not in res.headers


def test_whatsapp_number_html_escaping(client, monkeypatch):
    malicious_payload = "<script>alert(1)</script>"
    monkeypatch.setenv("WHATSAPP_NUMBER", malicious_payload)
    monkeypatch.setattr("app.WHATSAPP_NUMBER", malicious_payload)

    # Mock LANDING_FILE object so {{WHATSAPP_NUMBER}} is present in returned content
    class MockPath:
        def exists(self):
            return True
        def read_text(self, encoding="utf-8"):
            return "<html><body>WhatsApp: {{WHATSAPP_NUMBER}}</body></html>"

    monkeypatch.setattr("app.LANDING_FILE", MockPath())

    res = client.get("/")
    assert res.status_code == 200
    html_content = res.get_data(as_text=True)

    expected_escaped = html.escape(malicious_payload)
    assert expected_escaped in html_content
    assert "<script>alert(1)</script>" not in html_content


def test_cors_default_safe_origin(client, monkeypatch):
    # When CORS_ORIGINS is not set, default safe origin is allowed
    monkeypatch.delenv("CORS_ORIGINS", raising=False)

    # Safe default origin
    res = client.get("/", headers={"Origin": "https://truth-mirror.net"})
    assert res.headers.get("Access-Control-Allow-Origin") == "https://truth-mirror.net"

    # Untrusted origin should not be allowed
    res_untrusted = client.get("/", headers={"Origin": "https://evil.example.com"})
    assert res_untrusted.headers.get("Access-Control-Allow-Origin") != "https://evil.example.com"


def test_cors_configurable_via_env(client, monkeypatch):
    # Configure multiple allowed origins via CORS_ORIGINS
    monkeypatch.setenv("CORS_ORIGINS", "https://app.truth-mirror.net, https://admin.truth-mirror.net")

    # Allowed origin 1
    res1 = client.get("/", headers={"Origin": "https://app.truth-mirror.net"})
    assert res1.headers.get("Access-Control-Allow-Origin") == "https://app.truth-mirror.net"

    # Allowed origin 2
    res2 = client.get("/", headers={"Origin": "https://admin.truth-mirror.net"})
    assert res2.headers.get("Access-Control-Allow-Origin") == "https://admin.truth-mirror.net"

    # Disallowed origin
    res_disallowed = client.get("/", headers={"Origin": "https://malicious.org"})
    assert res_disallowed.headers.get("Access-Control-Allow-Origin") != "https://malicious.org"
