import pytest
from unittest.mock import patch, MagicMock
from truth_mirror.security import is_safe_url, BLOCKED_NETWORKS


def test_blocked_networks_defined():
    """Verify that BLOCKED_NETWORKS covers private and loopback IPv4/IPv6 ranges."""
    import ipaddress
    expected_prefixes = [
        "0.0.0.0/8",
        "10.0.0.0/8",
        "127.0.0.0/8",
        "169.254.0.0/16",
        "172.16.0.0/12",
        "192.168.0.0/16",
        "::1/128",
        "fc00::/7",
        "fe80::/10",
    ]
    actual_networks = [str(net) for net in BLOCKED_NETWORKS]
    for prefix in expected_prefixes:
        assert prefix in actual_networks, f"{prefix} should be in BLOCKED_NETWORKS"


@pytest.mark.parametrize(
    "unsafe_url",
    [
        "http://169.254.169.254/latest/meta-data/",
        "http://127.0.0.1:8080/",
        "http://localhost/",
        "http://192.168.1.1/",
        "http://10.0.0.1/",
        "http://172.16.0.1/",
        "http://[::1]/",
        "file:///etc/passwd",
        "gopher://evil.com",
        "ftp://foo.com",
        "",
        "not_a_valid_url",
        "http://",
        "https://",
    ],
)
def test_is_safe_url_blocks_unsafe_targets(unsafe_url):
    """is_safe_url must reject link-local, loopback, private IPs, non-http(s) schemes, and malformed URLs."""
    assert is_safe_url(unsafe_url) is False


def test_is_safe_url_blocks_dns_rebinding_loopback():
    """Hostnames that resolve to 127.0.0.1 must be rejected."""
    with patch("socket.getaddrinfo") as mock_getaddrinfo:
        # Simulate DNS resolution returning loopback IP 127.0.0.1
        mock_getaddrinfo.return_value = [
            (2, 0, 0, "", ("127.0.0.1", 0))
        ]
        assert is_safe_url("http://rebind.attacker.com/steal") is False


def test_is_safe_url_blocks_dns_rebinding_cloud_metadata():
    """Hostnames that resolve to 169.254.169.254 must be rejected."""
    with patch("socket.getaddrinfo") as mock_getaddrinfo:
        # Simulate DNS resolution returning AWS/GCP/Azure link-local metadata IP
        mock_getaddrinfo.return_value = [
            (2, 0, 0, "", ("169.254.169.254", 0))
        ]
        assert is_safe_url("http://cloud-meta.attacker.com/") is False


def test_is_safe_url_blocks_dns_rebinding_mixed_ips():
    """If any resolved IP is in a blocked network, is_safe_url must return False."""
    with patch("socket.getaddrinfo") as mock_getaddrinfo:
        # One public IP and one private IP
        mock_getaddrinfo.return_value = [
            (2, 0, 0, "", ("93.184.216.34", 0)),
            (2, 0, 0, "", ("10.0.0.5", 0)),
        ]
        assert is_safe_url("http://dual-homed.attacker.com/") is False


@pytest.mark.parametrize(
    "safe_url",
    [
        "https://www.reuters.com/world/news",
        "https://www.bbc.co.uk/news",
        "http://example.com/test",
    ],
)
def test_is_safe_url_allows_valid_public_domains(safe_url):
    """is_safe_url must accept valid public URLs that resolve to public IPs."""
    assert is_safe_url(safe_url) is True


def test_extract_article_text_blocks_ssrf_before_fetch():
    """extract_article_text must return '' immediately when passed an SSRF target without network requests."""
    from truth_mirror.retrieval_news import extract_article_text

    with patch("truth_mirror.retrieval_news.get_session") as mock_session:
        result = extract_article_text("http://169.254.169.254/latest/meta-data/")
        assert result == ""
        assert not mock_session.called


def test_fetch_via_google_translate_blocks_ssrf():
    """_fetch_via_google_translate must reject unsafe target URLs."""
    from truth_mirror.retrieval_news import _fetch_via_google_translate

    with patch("truth_mirror.retrieval_news.get_session") as mock_session:
        result = _fetch_via_google_translate("http://127.0.0.1:8080/admin")
        assert result == ""
        assert not mock_session.called


def test_fetch_via_amp_cache_blocks_ssrf():
    """_fetch_via_amp_cache must reject unsafe target URLs."""
    from truth_mirror.retrieval_news import _fetch_via_amp_cache

    with patch("truth_mirror.retrieval_news.get_session") as mock_session:
        result = _fetch_via_amp_cache("http://192.168.1.1/router")
        assert result == ""
        assert not mock_session.called


def test_fetch_via_wayback_blocks_ssrf():
    """_fetch_via_wayback must reject unsafe target URLs."""
    from truth_mirror.retrieval_news import _fetch_via_wayback

    with patch("truth_mirror.retrieval_news.get_session") as mock_session:
        result = _fetch_via_wayback("http://10.0.0.1/internal")
        assert result == ""
        assert not mock_session.called
