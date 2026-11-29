import json
from datetime import datetime, timezone, timedelta
from truth_mirror.caching import EvidenceCache
import app


def test_robots_and_llms_routes(tmp_path):
    test_app = app.create_app(test_config={"TESTING": True, "CACHE_DB_PATH": str(tmp_path / "c.db")})
    client = test_app.test_client()

    r_robots = client.get("/robots.txt")
    assert r_robots.status_code == 200
    assert "text/plain" in r_robots.headers["Content-Type"]
    assert "User-agent: GPTBot" in r_robots.text

    r_llms = client.get("/llms.txt")
    assert r_llms.status_code == 200
    assert "# Truth Mirror" in r_llms.text

    r_llms_full = client.get("/llms-full.txt")
    assert r_llms_full.status_code == 200
    assert "Methodology" in r_llms_full.text


def test_help_and_privacy_routes(tmp_path):
    test_app = app.create_app(test_config={"TESTING": True, "CACHE_DB_PATH": str(tmp_path / "c.db")})
    client = test_app.test_client()

    assert client.get("/help").status_code == 200
    assert client.get("/privacy").status_code == 200


def test_noindex_header_on_private_routes(tmp_path):
    test_app = app.create_app(test_config={"TESTING": True, "CACHE_DB_PATH": str(tmp_path / "c.db")})
    client = test_app.test_client()

    r_api = client.get("/api/cached-claims")
    assert r_api.headers.get("X-Robots-Tag") == "noindex, nofollow"

    r_login = client.get("/static/login.html")
    assert r_login.headers.get("X-Robots-Tag") == "noindex, nofollow"


def test_sitemap_xml_dynamic_generation(tmp_path):
    db_path = str(tmp_path / "test_sitemap.db")
    cache = EvidenceCache(db_path)

    active_claim = "Ceasefire negotiations begin in Geneva"
    cache.set_result(
        cache.normalize_claim_key(active_claim),
        {
            "claim": active_claim,
            "original_claim": active_claim,
            "verdict": "SUPPORTED",
            "verdict_data": {"verdict": "SUPPORTED", "confidence": 0.95},
            "source_analyses": [],
            "is_geopolitical": True,
            "timestamp": "2026-11-10T08:00:00"
        },
        temporal_type="current_state"
    )

    test_app = app.create_app(test_config={"TESTING": True, "CACHE_DB_PATH": db_path})
    client = test_app.test_client()

    res = client.get("/sitemap.xml")
    assert res.status_code == 200
    assert "application/xml" in res.headers["Content-Type"]
    assert "<loc>https://truth-mirror.net/</loc>" in res.text
    assert "<loc>https://truth-mirror.net/help</loc>" in res.text
    assert "<loc>https://truth-mirror.net/privacy</loc>" in res.text
    assert "/claim/ceasefire-negotiations-begin-in-geneva-" in res.text


def test_claim_permalink_rendering_and_claimreview_ld(tmp_path):
    db_path = str(tmp_path / "test_permalink.db")
    cache = EvidenceCache(db_path)

    claim_text = "Israel conducts military operations in Rafah"
    cache.set_result(
        cache.normalize_claim_key(claim_text),
        {
            "claim": claim_text,
            "original_claim": claim_text,
            "verdict": "PARTIALLY_SUPPORTED",
            "verdict_data": {
                "verdict": "PARTIALLY_SUPPORTED",
                "confidence": 0.88,
                "confidence_label": "High",
                "one_line_verdict": "Operations confirmed on ground with high civilian casualties.",
                "what_is_true": "Military advances verified by satellite.",
                "what_is_false": "Claims of full withdrawal are unevidenced.",
                "what_is_unclear": "Final status of humanitarian corridor."
            },
            "source_analyses": [
                {
                    "source_name": "Reuters",
                    "stance": "SUPPORT",
                    "summary": "Satellite confirms troop deployment.",
                    "url": "https://www.reuters.com/world/example"
                }
            ],
            "hidden_stories": [
                {"title": "Omitted Logistics", "explanation": "Border closure impacts aid."}
            ],
            "total_sources": 1,
            "is_geopolitical": True,
            "timestamp": "2026-11-10T09:00:00"
        },
        temporal_type="current_state"
    )

    test_app = app.create_app(test_config={"TESTING": True, "CACHE_DB_PATH": db_path})
    client = test_app.test_client()

    # Discover permalink from sitemap
    sitemap_res = client.get("/sitemap.xml")
    import re
    m = re.search(r"https://truth-mirror.net(/claim/[a-z0-9\-]+)", sitemap_res.text)
    assert m, "Claim URL not found in sitemap"
    path = m.group(1)

    # Fetch permalink
    res = client.get(path)
    assert res.status_code == 200
    assert "text/html" in res.headers["Content-Type"]
    assert "Israel conducts military operations in Rafah" in res.text
    assert "Partially supported" in res.text
    assert "Reuters" in res.text
    assert "Open in Truth Mirror" in res.text

    # Verify ClaimReview and BreadcrumbList JSON-LD structure
    assert "application/ld+json" in res.text
    assert '"@type": "ClaimReview"' in res.text
    assert '"@type": "BreadcrumbList"' in res.text
    assert '"claimReviewed": "Israel conducts military operations in Rafah"' in res.text
    assert '"ratingValue": 3' in res.text

    from bs4 import BeautifulSoup
    soup = BeautifulSoup(res.text, "html.parser")
    ld_script = soup.find("script", attrs={"type": "application/ld+json"})
    assert ld_script is not None
    ld_json = json.loads(ld_script.string)

    if "@graph" in ld_json:
        claim_review = next(item for item in ld_json["@graph"] if item.get("@type") == "ClaimReview")
        breadcrumbs = next(item for item in ld_json["@graph"] if item.get("@type") == "BreadcrumbList")
    else:
        claim_review = ld_json
        breadcrumbs = None

    assert claim_review["@type"] == "ClaimReview"
    assert claim_review["claimReviewed"] == "Israel conducts military operations in Rafah"
    assert claim_review["reviewRating"]["ratingValue"] == 3
    assert claim_review["reviewRating"]["alternateName"] == "Partially supported"

    item_reviewed = claim_review["itemReviewed"]
    assert item_reviewed["@type"] == "Claim"
    assert item_reviewed["name"] == "Israel conducts military operations in Rafah"
    assert "datePublished" in item_reviewed

    assert claim_review["author"]["@type"] == "NewsMediaOrganization"
    assert claim_review["author"]["name"] == "Truth Mirror"
    assert claim_review["author"]["url"] == "https://truth-mirror.net"

    assert claim_review["publisher"]["@type"] == "NewsMediaOrganization"
    assert claim_review["publisher"]["name"] == "Truth Mirror"
    assert claim_review["publisher"]["url"] == "https://truth-mirror.net"

    # BreadcrumbList validation
    assert breadcrumbs is not None
    assert breadcrumbs["@type"] == "BreadcrumbList"
    items = breadcrumbs["itemListElement"]
    assert len(items) == 3
    assert items[0]["position"] == 1
    assert items[0]["name"] == "Home"
    assert items[0]["item"] == "https://truth-mirror.net/"
    assert items[1]["position"] == 2
    assert items[1]["name"] == "Claim Analyses"
    assert items[1]["item"] == "https://truth-mirror.net/claim/"
    assert items[2]["position"] == 3
    assert items[2]["name"] == "Israel conducts military operations in Rafah"
    assert items[2]["item"] == f"https://truth-mirror.net{path}"

    # Robots meta tag snippet controls validation
    robots_meta = soup.find("meta", attrs={"name": "robots"})
    assert robots_meta is not None
    robots_content = robots_meta.get("content", "")
    assert "max-snippet:-1" in robots_content
    assert "max-image-preview:large" in robots_content
    assert "max-video-preview:-1" in robots_content
    assert "index, follow" in robots_content

    # OpenGraph article metadata validation
    og_pub = soup.find("meta", property="article:published_time")
    assert og_pub is not None and len(og_pub.get("content", "")) > 0
    og_author = soup.find("meta", property="article:author")
    assert og_author is not None and og_author.get("content") == "Truth Mirror"
    og_section = soup.find("meta", property="article:section")
    assert og_section is not None and og_section.get("content") == "Geopolitics"

    # Resource hints for external fonts
    dns_fonts = soup.find("link", rel=lambda r: r and "dns-prefetch" in r, href="https://fonts.googleapis.com")
    assert dns_fonts is not None
    dns_gstatic = soup.find("link", rel=lambda r: r and "dns-prefetch" in r, href="https://fonts.gstatic.com")
    assert dns_gstatic is not None
    pre_fonts = soup.find("link", rel=lambda r: r and "preconnect" in r, href="https://fonts.googleapis.com")
    assert pre_fonts is not None
    pre_gstatic = soup.find("link", rel=lambda r: r and "preconnect" in r, href="https://fonts.gstatic.com")
    assert pre_gstatic is not None


def test_claim_card_styling_and_angles(tmp_path):
    """Test claim card across different data angles: full rich data, color stances, minimal fallbacks, expired."""
    db_path = str(tmp_path / "rich_cache.db")
    cache = EvidenceCache(db_path)

    # Angle 1: Full rich data with multiple stances
    cache.set_result(
        cache.normalize_claim_key("Ukraine signs EU security agreement"),
        {
            "claim": "Ukraine signs EU security agreement",
            "verdict": "SUPPORTED",
            "confidence": 0.92,
            "verdict_data": {
                "verdict": "SUPPORTED",
                "confidence": 0.92,
                "confidence_label": "High",
                "one_line_verdict": "Bilateral treaties signed in Brussels with formal ratification.",
                "what_is_true": "Treaty signed by heads of state on Thursday.",
                "what_is_false": "No mutual defense clause was included contrary to social media claims.",
                "what_is_unclear": "Funding allocation timelines remain contested.",
                "full_reasoning": "Comprehensive cross-source validation confirms treaty signing."
            },
            "source_analyses": [
                {
                    "source_name": "Associated Press",
                    "stance": "supports",
                    "summary": "Official signing witnessed in Brussels.",
                    "url": "https://apnews.com/article/example"
                },
                {
                    "source_name": "TASS News Agency",
                    "stance": "contradicts",
                    "summary": "Russian officials claim treaty lacks international legitimacy.",
                    "url": "https://tass.com/example"
                },
                {
                    "source_name": "Al Jazeera",
                    "stance": "neutral",
                    "summary": "Regional analysis on broader geopolitical implications.",
                    "url": "https://aljazeera.com/example"
                }
            ],
            "hidden_stories": [
                {"title": "Energy Transit Clause", "explanation": "Gas transit agreement remains unaddressed."}
            ],
            "total_sources": 3,
            "is_geopolitical": True
        },
        temporal_type="current_state"
    )

    # Angle 2: Contradicted claim with minimal data
    cache.set_result(
        cache.normalize_claim_key("Moon landing was staged in Nevada"),
        {
            "claim": "Moon landing was staged in Nevada",
            "verdict": "CONTRADICTED",
            "confidence": 0.99,
            "verdict_data": {
                "verdict": "CONTRADICTED",
                "one_line_verdict": "Overwhelming scientific, telemetry, and photographic evidence proves Apollo landings."
            },
            "source_analyses": [],
            "hidden_stories": []
        },
        temporal_type="historical"
    )

    test_app = app.create_app(test_config={"TESTING": True, "CACHE_DB_PATH": db_path})
    client = test_app.test_client()

    # Discover Ukraine claim from sitemap
    sitemap = client.get("/sitemap.xml").text
    import re
    m_ukraine = re.search(r"https://truth-mirror.net(/claim/ukraine-signs-eu-security-agreement-[0-9a-f]{12})", sitemap)
    assert m_ukraine, "Ukraine claim not found in sitemap"

    res_ukraine = client.get(m_ukraine.group(1))
    assert res_ukraine.status_code == 200
    text_u = res_ukraine.text

    # Header and branding
    assert "TRUTH<span>MIRROR</span>" in text_u
    assert "Geopolitical Intelligence Engine" in text_u

    # Verdict badge with green glow
    assert "Supported" in text_u
    assert "92%" in text_u

    # Findings grid sections
    assert "Verified Facts" in text_u
    assert "Treaty signed by heads of state" in text_u
    assert "Disproven / Unevidenced" in text_u
    assert "No mutual defense clause" in text_u
    assert "Unclear / Disputed Nuances" in text_u

    # Sources and Color-coded stance pills
    assert "<h2>Sources</h2>" in text_u or "Sources" in text_u
    assert "stance-support" in text_u
    assert "stance-contradict" in text_u
    assert "stance-neutral" in text_u
    assert "Associated Press" in text_u
    assert "TASS News Agency" in text_u
    assert "Al Jazeera" in text_u

    # Hidden stories
    assert "Energy Transit Clause" in text_u

    # CTA Button
    assert "Open in Truth Mirror" in text_u
    assert "btn-workspace-wrap" in text_u

    # Check Angle 2: Contradicted claim with minimal data
    m_moon = re.search(r"https://truth-mirror.net(/claim/moon-landing-was-staged-in-nevada-[0-9a-f]{12})", sitemap)
    assert m_moon, "Moon claim not found in sitemap"

    res_moon = client.get(m_moon.group(1))
    assert res_moon.status_code == 200
    text_m = res_moon.text
    assert "Contradicted" in text_m
    assert "Overwhelming scientific" in text_m
    assert "Open in Truth Mirror" in text_m


def test_expired_claim_robots_and_banner(tmp_path):
    """Ensure expired claims receive noindex, follow in robots meta tag and display archive banner."""
    db_path = str(tmp_path / "expired_cache.db")
    cache = EvidenceCache(db_path)

    claim_text = "Historical treaty was signed in 1994"
    norm_key = cache.normalize_claim_key(claim_text)
    cache.set_result(
        norm_key,
        {
            "claim": claim_text,
            "verdict": "SUPPORTED",
            "verdict_data": {
                "verdict": "SUPPORTED",
                "one_line_verdict": "Treaty signed in 1994 per historical archives."
            },
            "source_analyses": [],
            "hidden_stories": [],
            "timestamp": "2020-01-01T00:00:00"
        },
        temporal_type="historical"
    )

    test_app = app.create_app(test_config={"TESTING": True, "CACHE_DB_PATH": db_path})
    client = test_app.test_client()

    # Discover claim_id and expire it
    import sqlite3
    from seo import ensure_claim_ids
    conn = sqlite3.connect(db_path)
    ensure_claim_ids(conn)
    cursor = conn.execute("SELECT claim_id FROM result_cache WHERE key = ?", (norm_key,))
    cid = cursor.fetchone()[0]
    conn.execute(
        "UPDATE result_cache SET expires_at = '2020-01-02T00:00:00' WHERE claim_id = ?",
        (cid,)
    )
    conn.commit()
    conn.close()

    res = client.get(f"/claim/{cid}")
    assert res.status_code == 200
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(res.text, "html.parser")

    robots = soup.find("meta", attrs={"name": "robots"})
    assert robots is not None
    assert robots["content"] == "noindex, follow"

    assert "Archived Analysis Snapshot" in res.text


def test_claim_index_redirect(tmp_path):
    """Ensure /claim and /claim/ cleanly redirect to homepage via 301."""
    test_app = app.create_app(test_config={"TESTING": True, "CACHE_DB_PATH": str(tmp_path / "c.db")})
    client = test_app.test_client()

    for path in ["/claim", "/claim/"]:
        res = client.get(path, follow_redirects=False)
        assert res.status_code == 301
        assert res.headers["Location"].endswith("/")


def test_claim_page_social_and_head_tags_integrity(tmp_path):
    """Ensure dynamic claim page includes full social tags: og:image dimensions, theme-color, canonical."""
    db_path = str(tmp_path / "claim_head.db")
    cache = EvidenceCache(db_path)
    claim_text = "Global summit reaches accord on semiconductor tariffs"
    cache.set_result(
        cache.normalize_claim_key(claim_text),
        {
            "claim": claim_text,
            "verdict": "SUPPORTED",
            "verdict_data": {
                "verdict": "SUPPORTED",
                "confidence": 0.91,
                "confidence_label": "High",
                "one_line_verdict": "Tariff accord announced in joint communique."
            },
            "source_analyses": [],
            "hidden_stories": [],
            "timestamp": "2026-11-10T12:00:00"
        },
        temporal_type="current_state"
    )

    test_app = app.create_app(test_config={"TESTING": True, "CACHE_DB_PATH": db_path})
    client = test_app.test_client()

    sitemap_res = client.get("/sitemap.xml")
    import re
    m = re.search(r"https://truth-mirror.net(/claim/[a-z0-9\-]+)", sitemap_res.text)
    assert m
    path = m.group(1)

    res = client.get(path)
    assert res.status_code == 200
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(res.text, "html.parser")

    # Theme color
    theme_color = soup.find("meta", attrs={"name": "theme-color"})
    assert theme_color and theme_color["content"] == "#0d1117"

    # OpenGraph image dimensions
    og_w = soup.find("meta", property="og:image:width")
    assert og_w and og_w["content"] == "1200"
    og_h = soup.find("meta", property="og:image:height")
    assert og_h and og_h["content"] == "630"

    # Canonical
    canonical = soup.find("link", rel="canonical")
    assert canonical and canonical["href"].startswith("https://truth-mirror.net/claim/")


def test_zero_localhost_across_all_seo_endpoints(tmp_path):
    """Verify that all public SEO endpoints and generated HTML contain zero localhost or 127.0.0.1 references."""
    db_path = str(tmp_path / "all_endpoints.db")
    cache = EvidenceCache(db_path)
    cache.set_result(
        cache.normalize_claim_key("Test disputed claim"),
        {
            "claim": "Test disputed claim",
            "verdict": "SUPPORTED",
            "verdict_data": {"verdict": "SUPPORTED"},
            "source_analyses": [],
            "hidden_stories": [],
            "timestamp": "2026-11-10T12:00:00"
        },
        temporal_type="current_state"
    )

    test_app = app.create_app(test_config={"TESTING": True, "CACHE_DB_PATH": db_path})
    client = test_app.test_client()

    endpoints = [
        "/robots.txt",
        "/llms.txt",
        "/llms-full.txt",
        "/sitemap.xml",
        "/help",
        "/privacy",
    ]

    for ep in endpoints:
        res = client.get(ep)
        assert res.status_code == 200, f"Endpoint {ep} returned {res.status_code}"
        txt = res.text.lower()
        assert "localhost" not in txt, f"Localhost found in {ep}"
        assert "127.0.0.1" not in txt, f"127.0.0.1 found in {ep}"
