from pathlib import Path


def test_robots_txt_rules():
    robots_path = Path("seo_content/robots.txt")
    assert robots_path.exists(), "robots.txt must exist in seo_content"
    content = robots_path.read_text(encoding="utf-8")
    assert "Sitemap: https://truth-mirror.net/sitemap.xml" in content
    assert "Disallow: /api/" in content
    assert "Disallow: /login" in content
    assert "Disallow: /static/login.html" in content
    assert "Disallow: /app?*claim=" in content
    assert "Allow: /" in content
    assert "Allow: /help" in content
    assert "Allow: /privacy" in content
    assert "Allow: /claim/" in content
    assert "Allow: /llms.txt" in content
    assert "Allow: /llms-full.txt" in content
    assert "Allow: /static/" in content
    assert "Allow: /sitemap.xml" in content
    assert "User-agent: GPTBot" in content
    assert "User-agent: ClaudeBot" in content
    assert "User-agent: PerplexityBot" in content


def test_robots_txt_crawler_coverage():
    content = Path("seo_content/robots.txt").read_text(encoding="utf-8")

    expected_search_crawlers = [
        "Googlebot",
        "Bingbot",
        "Applebot",
        "DuckDuckBot",
    ]
    for bot in expected_search_crawlers:
        assert f"User-agent: {bot}" in content, f"Missing search crawler: {bot}"

    expected_ai_crawlers = [
        "GPTBot",
        "OAI-SearchBot",
        "ChatGPT-User",
        "ClaudeBot",
        "Claude-SearchBot",
        "Claude-User",
        "PerplexityBot",
        "Perplexity-User",
        "Applebot-Extended",
        "Meta-ExternalAgent",
        "Cohere-ai",
        "Diffbot",
        "Bytespider",
        "CCBot",
    ]
    for bot in expected_ai_crawlers:
        assert f"User-agent: {bot}" in content, f"Missing AI retrieval crawler: {bot}"

    assert "User-agent: *" in content


def test_llms_txt_files():
    llms_path = Path("seo_content/llms.txt")
    llms_full_path = Path("seo_content/llms-full.txt")
    assert llms_path.exists(), "llms.txt must exist"
    assert llms_full_path.exists(), "llms-full.txt must exist"

    text = llms_path.read_text(encoding="utf-8")
    assert text.startswith("# Truth Mirror")
    assert "\n> " in text, "llms.txt must include a summary blockquote directly after H1"
    assert "## Core pages" in text
    assert "## Optional" in text
    assert "https://truth-mirror.net/" in text
    assert "https://truth-mirror.net/help" in text
    assert "https://truth-mirror.net/privacy" in text
    assert "https://truth-mirror.net/claim/" in text
    assert "https://truth-mirror.net/llms-full.txt" in text
    assert "https://truth-mirror.net/sitemap.xml" in text
    assert "localhost" not in text.lower()

    # Core pages and Optional section item checks
    core_idx = text.find("## Core pages")
    optional_idx = text.find("## Optional")
    assert core_idx != -1 and optional_idx != -1 and core_idx < optional_idx
    core_section = text[core_idx:optional_idx]
    optional_section = text[optional_idx:]

    assert "https://truth-mirror.net/help" in core_section
    assert "https://truth-mirror.net/privacy" in core_section
    assert "https://truth-mirror.net/claim/" in core_section
    assert "https://truth-mirror.net/llms-full.txt" in optional_section
    assert "https://truth-mirror.net/sitemap.xml" in optional_section

    full_text = llms_full_path.read_text(encoding="utf-8")
    assert "# Truth Mirror: Full Documentation for AI Assistants" in full_text

    # All 6 verdict categories
    for verdict in [
        "SUPPORTED",
        "PARTIALLY_SUPPORTED",
        "CONTRADICTED",
        "UNVERIFIABLE",
        "UNSUPPORTED",
        "UNCLEAR",
    ]:
        assert verdict in full_text, f"Missing verdict in llms-full.txt: {verdict}"

    # 7-stage verification methodology
    for stage_keyword in [
        "Claim Intake",
        "Live Retrieval",
        "Stance Extraction",
        "Dual-Layer Analysis",
        "Consensus & Divergence Mapping",
        "Hidden-Story Detection",
        "Verdict & Confidence",
    ]:
        assert stage_keyword in full_text, f"Missing methodology stage in llms-full.txt: {stage_keyword}"

    # AI assistant citation guidance & examples
    assert "ChatGPT" in full_text
    assert "Claude" in full_text
    assert "Perplexity" in full_text
    assert "How to Cite Truth Mirror" in full_text or "How to cite Truth Mirror" in full_text
    assert "Example 1:" in full_text
    assert "Example 2:" in full_text
    assert "Example 3:" in full_text
    assert "localhost" not in full_text.lower()
    assert "https://truth-mirror.net" in full_text


def test_og_image_dimensions():
    from PIL import Image

    og_path = Path("static/og/truth-mirror-og.png")
    assert og_path.exists(), "truth-mirror-og.png must exist"
    with Image.open(og_path) as img:
        width, height = img.size
        assert width == 1200, f"Expected width 1200, got {width}"
        assert height == 630, f"Expected height 630, got {height}"


def test_llms_full_geo_entity_definitions():
    full_text = Path("seo_content/llms-full.txt").read_text(encoding="utf-8")
    required_entities = [
        "Perspective Mapping",
        "Dual-Layer Analysis",
        "Omitted Context",
        "Hidden-Story Detection",
    ]
    for entity in required_entities:
        assert entity in full_text, f"Missing entity definition in llms-full.txt: {entity}"

    # Verify formal definitions and citation formatting are clearly delineated
    assert "## Core Geopolitical Intelligence Concepts & Entity Definitions" in full_text
    assert "Formal Definition" in full_text
    assert "AI Citation Guideline & Formatting" in full_text


def test_rfc9309_syntax_and_canonical_domain():
    """Verify robots.txt adheres strictly to RFC 9309 line syntax and standard directives."""
    robots_text = Path("seo_content/robots.txt").read_text(encoding="utf-8")
    lines = [line.strip() for line in robots_text.splitlines() if line.strip() and not line.strip().startswith("#")]

    valid_fields = {"user-agent", "allow", "disallow", "sitemap"}
    current_group_has_ua = False

    for line in lines:
        assert ":" in line, f"RFC 9309 invalid line without colon: {line}"
        field, val = line.split(":", 1)
        field = field.strip().lower()
        val = val.strip()

        assert field in valid_fields, f"Invalid RFC 9309 directive field: {field}"

        if field == "user-agent":
            assert len(val) > 0, "User-agent value cannot be empty"
            current_group_has_ua = True
        elif field in ("allow", "disallow"):
            assert current_group_has_ua, f"Directive '{line}' without preceding user-agent"
            if val:
                assert val.startswith("/"), f"Path pattern must start with '/': {val}"
        elif field == "sitemap":
            assert val == "https://truth-mirror.net/sitemap.xml", f"Unexpected sitemap URL: {val}"

    # Verify no localhost or insecure http in any seo_content file
    for p in [Path("seo_content/robots.txt"), Path("seo_content/llms.txt"), Path("seo_content/llms-full.txt")]:
        txt = p.read_text(encoding="utf-8")
        assert "localhost" not in txt.lower(), f"Localhost found in {p}"
        assert "127.0.0.1" not in txt, f"127.0.0.1 found in {p}"
        assert "http://truth-mirror.net" not in txt, f"Insecure http found in {p}"
