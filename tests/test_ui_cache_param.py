from pathlib import Path


def test_script_js_contains_cached_query_handling():
    script_path = Path("static/script.js")
    assert script_path.exists()
    content = script_path.read_text(encoding="utf-8")
    assert 'urlParams.get("is_cached")' in content
    assert "data._from_cache" in content
    assert "Checking verification cache..." in content
    assert "res.status === 202" in content
    assert "cache-source-badge" in content


def test_landing_js_contains_cache_navigation():
    landing_path = Path("static/landing.js")
    assert landing_path.exists()
    content = landing_path.read_text(encoding="utf-8")
    assert 'targetUrl.searchParams.set("is_cached", "1");' in content


def test_dom_ids_presence():
    landing_html = Path("static/landing.html").read_text(encoding="utf-8")
    index_html = Path("static/index.html").read_text(encoding="utf-8")

    assert 'id="cacheDropdown"' in landing_html
    assert 'id="cacheList"' in landing_html
    assert 'id="skeletonContainer"' in index_html
    assert 'id="pipelineTracker"' in index_html
