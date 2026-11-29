import pytest
from unittest.mock import patch, MagicMock
from truth_mirror.retrieval_news import _parse_content, GDELTConnector


def test_parse_content_oversized_pdf_returns_empty():
    """_parse_content must return empty string for PDF exceeding 5MB limit."""
    oversized_pdf = b"%PDF-1.4" + b"0" * (6 * 1024 * 1024)
    result = _parse_content(oversized_pdf, "application/pdf", "https://example.com/huge.pdf")
    assert result == ""


def test_parse_content_oversized_html_returns_empty():
    """_parse_content must return empty string for HTML exceeding 5MB limit."""
    oversized_html = b"<html><body>" + b"<p>text</p>" * 1000000 + b"</body></html>"
    assert len(oversized_html) > 5 * 1024 * 1024
    result = _parse_content(oversized_html, "text/html", "https://example.com/huge.html")
    assert result == ""


@patch("truth_mirror.retrieval_news.gdelt_limiter.wait")
@patch("truth_mirror.retrieval_news.get_session")
@patch("time.sleep")
def test_gdelt_connector_uses_https(mock_sleep, mock_get_session, mock_limiter):
    """GDELTConnector.retrieve must query https://api.gdeltproject.org, never http://."""
    connector = GDELTConnector()

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.headers = {"Content-Type": "application/json"}
    mock_resp.json.return_value = {"articles": []}
    mock_get_session.return_value.get.return_value = mock_resp

    connector.retrieve("election results")

    assert mock_get_session.return_value.get.called
    called_url = mock_get_session.return_value.get.call_args[0][0]
    assert called_url.startswith("https://api.gdeltproject.org")
    assert not called_url.startswith("http://")
