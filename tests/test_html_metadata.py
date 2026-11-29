import json
from pathlib import Path
from bs4 import BeautifulSoup


def test_landing_html_metadata():
    html = Path("static/landing.html").read_text(encoding="utf-8")
    soup = BeautifulSoup(html, "html.parser")

    # Title & Description
    assert "Truth Mirror" in soup.title.string
    desc = soup.find("meta", attrs={"name": "description"})
    assert desc and len(desc["content"]) > 30

    # Canonical link
    canonical = soup.find("link", attrs={"rel": "canonical"})
    assert canonical and canonical["href"] == "https://truth-mirror.net/"

    # OpenGraph tags
    assert soup.find("meta", property="og:type")["content"] == "website"
    assert soup.find("meta", property="og:url")["content"] == "https://truth-mirror.net/"
    assert "truth-mirror-og.png" in soup.find("meta", property="og:image")["content"]

    # Twitter card
    assert soup.find("meta", attrs={"name": "twitter:card"})["content"] == "summary_large_image"

    # Schema.org JSON-LD
    scripts = soup.find_all("script", attrs={"type": "application/ld+json"})
    assert len(scripts) >= 1
    ld_data = json.loads(scripts[0].string)
    graph = ld_data.get("@graph", [])

    org = next((item for item in graph if "Organization" in str(item.get("@type"))), None)
    assert org is not None
    assert "NewsMediaOrganization" in org.get("@type")
    assert "Organization" in org.get("@type")
    assert org.get("publishingPrinciples") == "https://truth-mirror.net/help"
    assert "Geopolitics" in org.get("knowsAbout", [])
    assert "Fact Checking" in org.get("knowsAbout", [])

    website = next((item for item in graph if item.get("@type") == "WebSite"), None)
    assert website is not None
    pa = website.get("potentialAction", {})
    assert pa.get("@type") == "SearchAction"
    assert pa.get("target") == "https://truth-mirror.net/app?claim={search_term_string}"
    assert pa.get("query-input") == "required name=search_term_string"

    webapp = next((item for item in graph if item.get("@type") == "WebApplication"), None)
    assert webapp is not None
    assert webapp.get("url") == "https://truth-mirror.net/app"


def test_schema_org_rich_snippets():
    html = Path("static/landing.html").read_text(encoding="utf-8")
    assert '"NewsMediaOrganization"' in html
    assert "search_term_string" in html
    assert '"SearchAction"' in html
    assert '"publishingPrinciples"' in html


def test_index_html_metadata():
    html = Path("static/index.html").read_text(encoding="utf-8")
    soup = BeautifulSoup(html, "html.parser")

    canonical = soup.find("link", attrs={"rel": "canonical"})
    assert canonical and canonical["href"] == "https://truth-mirror.net/app"

    desc = soup.find("meta", attrs={"name": "description"})
    assert desc and "claim" in desc["content"].lower()

    assert soup.find("meta", property="og:url")["content"] == "https://truth-mirror.net/app"
    assert soup.find("meta", attrs={"name": "twitter:card"})["content"] == "summary_large_image"


def test_all_static_pages_social_metadata():
    expected_pages = {
        "landing.html": "https://truth-mirror.net/",
        "index.html": "https://truth-mirror.net/app",
        "help.html": "https://truth-mirror.net/help",
        "privacy.html": "https://truth-mirror.net/privacy",
    }

    for filename, expected_canonical in expected_pages.items():
        file_path = Path("static") / filename
        assert file_path.exists(), f"{filename} does not exist"
        soup = BeautifulSoup(file_path.read_text(encoding="utf-8"), "html.parser")

        # Canonical
        canonical = soup.find("link", attrs={"rel": "canonical"})
        assert canonical is not None, f"Missing canonical in {filename}"
        assert canonical["href"] == expected_canonical, f"Wrong canonical in {filename}: {canonical['href']}"

        # Theme color
        theme_color = soup.find("meta", attrs={"name": "theme-color"})
        assert theme_color is not None, f"Missing theme-color in {filename}"
        assert theme_color["content"] == "#0d1117"

        # OpenGraph core tags
        og_type = soup.find("meta", property="og:type")
        assert og_type and og_type["content"] == "website", f"Missing or invalid og:type in {filename}"

        og_site_name = soup.find("meta", property="og:site_name")
        assert og_site_name and og_site_name["content"] == "Truth Mirror", f"Missing or invalid og:site_name in {filename}"

        og_url = soup.find("meta", property="og:url")
        assert og_url and og_url["content"] == expected_canonical, f"Missing or invalid og:url in {filename}"

        og_title = soup.find("meta", property="og:title")
        assert og_title and len(og_title["content"].strip()) > 0, f"Missing og:title in {filename}"

        og_desc = soup.find("meta", property="og:description")
        assert og_desc and len(og_desc["content"].strip()) > 20, f"Missing og:description in {filename}"

        og_image = soup.find("meta", property="og:image")
        assert og_image and og_image["content"] == "https://truth-mirror.net/static/og/truth-mirror-og.png", f"Missing or invalid og:image in {filename}"

        og_w = soup.find("meta", property="og:image:width")
        assert og_w and og_w["content"] == "1200", f"Missing og:image:width in {filename}"

        og_h = soup.find("meta", property="og:image:height")
        assert og_h and og_h["content"] == "630", f"Missing og:image:height in {filename}"

        # Twitter tags
        tw_card = soup.find("meta", attrs={"name": "twitter:card"})
        assert tw_card and tw_card["content"] == "summary_large_image", f"Missing twitter:card in {filename}"

        tw_title = soup.find("meta", attrs={"name": "twitter:title"})
        assert tw_title and len(tw_title["content"].strip()) > 0, f"Missing twitter:title in {filename}"

        tw_desc = soup.find("meta", attrs={"name": "twitter:description"})
        assert tw_desc and len(tw_desc["content"].strip()) > 20, f"Missing twitter:description in {filename}"

        tw_image = soup.find("meta", attrs={"name": "twitter:image"})
        assert tw_image and tw_image["content"] == "https://truth-mirror.net/static/og/truth-mirror-og.png", f"Missing twitter:image in {filename}"

        # Title tag length check (<= 65 chars)
        title_text = soup.title.string.strip() if soup.title and soup.title.string else ""
        assert len(title_text) > 0, f"Missing title in {filename}"
        assert len(title_text) <= 65, f"Title in {filename} exceeds 65 chars ({len(title_text)}): {title_text}"

        # Meta description length check (120 - 165 chars)
        desc = soup.find("meta", attrs={"name": "description"})
        assert desc and desc.get("content"), f"Missing meta description in {filename}"
        desc_text = desc["content"].strip()
        assert 120 <= len(desc_text) <= 165, f"Description in {filename} length {len(desc_text)} outside 120-165 range: {desc_text}"

        # Robots snippet controls
        robots = soup.find("meta", attrs={"name": "robots"})
        assert robots and robots.get("content"), f"Missing robots tag in {filename}"
        robots_content = robots["content"]
        assert "max-snippet:-1" in robots_content, f"Missing max-snippet:-1 in robots tag for {filename}"
        assert "max-image-preview:large" in robots_content, f"Missing max-image-preview:large in robots tag for {filename}"
        assert "max-video-preview:-1" in robots_content, f"Missing max-video-preview:-1 in robots tag for {filename}"
        assert "index, follow" in robots_content, f"Missing index, follow in robots tag for {filename}"

        # Resource hints (dns-prefetch and preconnect for Google Fonts)
        dns_prefetch = [link["href"] for link in soup.find_all("link", attrs={"rel": "dns-prefetch"})]
        preconnect = [link["href"] for link in soup.find_all("link", attrs={"rel": "preconnect"})]
        assert "https://fonts.googleapis.com" in dns_prefetch, f"Missing fonts.googleapis.com dns-prefetch in {filename}"
        assert "https://fonts.gstatic.com" in dns_prefetch, f"Missing fonts.gstatic.com dns-prefetch in {filename}"
        assert "https://fonts.googleapis.com" in preconnect, f"Missing fonts.googleapis.com preconnect in {filename}"
        assert "https://fonts.gstatic.com" in preconnect, f"Missing fonts.gstatic.com preconnect in {filename}"


def test_on_page_seo_ctr_and_resource_hints():
    expected_pages = ["landing.html", "index.html", "help.html", "privacy.html"]
    for filename in expected_pages:
        soup = BeautifulSoup(Path("static", filename).read_text(encoding="utf-8"), "html.parser")

        # Title: <= 65 chars, brand presence
        assert soup.title and soup.title.string
        assert len(soup.title.string.strip()) <= 65
        assert "Truth Mirror" in soup.title.string

        # Description: strictly between 120 and 165 chars
        desc = soup.find("meta", attrs={"name": "description"})
        assert desc and desc.get("content")
        assert 120 <= len(desc["content"].strip()) <= 165

        # Robots snippet directives
        robots = soup.find("meta", attrs={"name": "robots"})
        assert robots and robots.get("content")
        assert "max-snippet:-1" in robots["content"]
        assert "index, follow" in robots["content"]


def test_help_html_faq_schema():
    html = Path("static/help.html").read_text(encoding="utf-8")
    soup = BeautifulSoup(html, "html.parser")
    scripts = soup.find_all("script", attrs={"type": "application/ld+json"})
    assert len(scripts) >= 1, "help.html must contain at least one JSON-LD script"

    faq_data = None
    for s in scripts:
        data = json.loads(s.string)
        if data.get("@type") == "FAQPage":
            faq_data = data
            break
        elif "@graph" in data:
            for item in data["@graph"]:
                if item.get("@type") == "FAQPage":
                    faq_data = item
                    break

    assert faq_data is not None, "FAQPage schema not found in help.html"
    assert faq_data.get("@type") == "FAQPage"
    main_entity = faq_data.get("mainEntity", [])
    assert len(main_entity) >= 3, f"Expected at least 3 FAQ questions, found {len(main_entity)}"

    for item in main_entity:
        assert item.get("@type") == "Question"
        assert len(item.get("name", "").strip()) > 0
        answer = item.get("acceptedAnswer", {})
        assert answer.get("@type") == "Answer"
        assert len(answer.get("text", "").strip()) > 0


def test_landing_html_geo_definitions():
    html = Path("static/landing.html").read_text(encoding="utf-8")
    assert "Perspective Mapping" in html
    assert "Dual-Layer Ground Fact Verification" in html or "Dual-Layer Analysis" in html
    assert "Hidden-Story Detection" in html


def test_all_json_ld_scripts_valid_and_schema_org():
    """Verify that every JSON-LD script block across all static HTML files parses cleanly and uses Schema.org."""
    static_dir = Path("static")
    json_ld_count = 0
    for html_file in static_dir.glob("*.html"):
        soup = BeautifulSoup(html_file.read_text(encoding="utf-8"), "html.parser")
        scripts = soup.find_all("script", attrs={"type": "application/ld+json"})
        for script in scripts:
            assert script.string and script.string.strip(), f"Empty JSON-LD in {html_file.name}"
            data = json.loads(script.string)
            json_ld_count += 1
            assert data.get("@context") in ("https://schema.org", "http://schema.org"), f"Invalid @context in {html_file.name}"
    assert json_ld_count >= 2, f"Expected at least 2 JSON-LD blocks across static HTML, found {json_ld_count}"


def test_internal_links_canonical_routes():
    """Verify that landing, help, and privacy pages use clean canonical routes (/help, /privacy) for navigation."""
    for filename in ["landing.html", "help.html", "privacy.html"]:
        content = Path("static", filename).read_text(encoding="utf-8")
        assert 'href="/help"' in content, f"{filename} does not link to canonical /help"
        assert 'href="/privacy"' in content, f"{filename} does not link to canonical /privacy"
        assert 'href="/static/help.html"' not in content, f"{filename} still has legacy /static/help.html link"
        assert 'href="/static/privacy.html"' not in content, f"{filename} still has legacy /static/privacy.html link"


def test_login_page_noindex_and_security():
    """Verify static/login.html has noindex meta robots tag and zero indexing exposure."""
    html = Path("static/login.html").read_text(encoding="utf-8")
    soup = BeautifulSoup(html, "html.parser")
    robots = soup.find("meta", attrs={"name": "robots"})
    assert robots is not None, "login.html missing robots meta tag"
    assert "noindex" in robots["content"]
    assert "nofollow" in robots["content"]


def test_zero_localhost_in_static_html():
    """Verify no static HTML file contains localhost or 127.0.0.1 references."""
    for html_file in Path("static").glob("*.html"):
        txt = html_file.read_text(encoding="utf-8").lower()
        assert "localhost" not in txt, f"Localhost found in {html_file.name}"
        assert "127.0.0.1" not in txt, f"127.0.0.1 found in {html_file.name}"



