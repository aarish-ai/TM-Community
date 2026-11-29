"""SEO, Sitemaps, and Public Claim Permalinks Blueprint for Truth Mirror."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import html
import json
import os
from pathlib import Path
import re
import sqlite3
from typing import Any, Dict, Optional
import urllib.parse

from flask import Blueprint, Response, current_app, request

seo_bp = Blueprint("seo", __name__)

BASE_DIR = Path(__file__).parent
SEO_DIR = BASE_DIR / "seo_content"
STATIC_DIR = BASE_DIR / "static"

CANONICAL_DOMAIN = "https://truth-mirror.net"

VERDICT_DISPLAY = {
    "SUPPORTED": "Supported",
    "PARTIALLY_SUPPORTED": "Partially supported",
    "CONTRADICTED": "Contradicted",
    "UNVERIFIABLE": "Unverifiable",
    "UNSUPPORTED": "Unsupported",
    "UNCLEAR": "Unclear",
}

RATING_VALUES = {
    "SUPPORTED": 5,
    "PARTIALLY_SUPPORTED": 3,
    "CONTRADICTED": 1,
    "UNVERIFIABLE": 2,
    "UNSUPPORTED": 1,
    "UNCLEAR": 2,
}


def slugify(text: str, max_words: int = 8) -> str:
    """Convert text to URL slug using alphanumeric words joined by hyphens."""
    words = re.findall(r"[a-z0-9]+", text.lower())
    if max_words and len(words) > max_words:
        words = words[:max_words]
    return "-".join(words)


def ensure_claim_ids(conn: sqlite3.Connection) -> None:
    """Ensure claim_id column and index exist on result_cache and backfill if missing."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS result_cache (
            key TEXT PRIMARY KEY,
            data TEXT,
            temporal_type TEXT DEFAULT 'current_state',
            timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
            expires_at DATETIME,
            claim_id TEXT
        )
        """
    )
    cursor = conn.execute("PRAGMA table_info(result_cache)")
    cols = [row[1] for row in cursor.fetchall()]
    if "claim_id" not in cols:
        conn.execute("ALTER TABLE result_cache ADD COLUMN claim_id TEXT")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_result_cache_claim_id ON result_cache(claim_id)")

    cursor = conn.execute("SELECT key FROM result_cache WHERE claim_id IS NULL OR claim_id = ''")
    rows = cursor.fetchall()
    for (k,) in rows:
        cid = hashlib.sha256(k.encode("utf-8")).hexdigest()[:12]
        conn.execute("UPDATE result_cache SET claim_id = ? WHERE key = ?", (cid, k))
    if rows:
        conn.commit()


def get_db_conn() -> sqlite3.Connection:
    """Connect to SQLite cache database with WAL mode."""
    db_path = current_app.config.get("CACHE_DB_PATH") or os.environ.get("CACHE_DB_PATH", ".tm_cache.db")
    conn = sqlite3.connect(db_path, timeout=5.0)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=5000")
    ensure_claim_ids(conn)
    return conn


def build_view(d: dict, timestamp: str = "") -> dict:
    """Extract and normalize claim data for HTML view rendering."""
    claim = d.get("original_claim") or d.get("claim") or ""
    verdict = d.get("verdict") or d.get("final_verdict") or "Unclear"
    verdict_upper = str(verdict).upper().replace(" ", "_")
    verdict_label = VERDICT_DISPLAY.get(verdict_upper, str(verdict).replace("_", " ").title())
    rating_val = RATING_VALUES.get(verdict_upper, 3)

    vd = d.get("verdict_data") or {}
    confidence = vd.get("confidence") or d.get("confidence") or 0.0
    try:
        confidence_float = float(confidence)
    except (ValueError, TypeError):
        confidence_float = 0.0

    confidence_label = vd.get("confidence_label")
    if not confidence_label:
        if confidence_float >= 0.8:
            confidence_label = "High"
        elif confidence_float >= 0.5:
            confidence_label = "Medium"
        else:
            confidence_label = "Low"

    one_line_verdict = vd.get("one_line_verdict") or ""
    full_reasoning = vd.get("full_reasoning") or d.get("reasoning") or d.get("evidence_summary") or ""
    what_is_true = vd.get("what_is_true") or ""
    what_is_false = vd.get("what_is_false") or ""
    what_is_unclear = vd.get("what_is_unclear") or ""

    source_analyses = d.get("source_analyses") or []
    hidden_stories = d.get("hidden_stories") or []

    ts = d.get("timestamp") or d.get("generated_at") or timestamp or datetime.now(timezone.utc).isoformat()
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        date_str = dt.strftime("%B %d, %Y at %H:%M UTC")
        date_iso = dt.date().isoformat()
    except Exception:
        date_str = ts
        date_iso = ts.split("T")[0] if "T" in ts else ts

    return {
        "claim": claim,
        "verdict": verdict,
        "verdict_label": verdict_label,
        "rating_value": rating_val,
        "confidence": confidence_float,
        "confidence_pct": int(round(confidence_float * 100)) if confidence_float <= 1.0 else int(round(confidence_float)),
        "confidence_label": confidence_label,
        "one_line_verdict": one_line_verdict,
        "full_reasoning": full_reasoning,
        "what_is_true": what_is_true,
        "what_is_false": what_is_false,
        "what_is_unclear": what_is_unclear,
        "source_analyses": source_analyses,
        "hidden_stories": hidden_stories,
        "timestamp": ts,
        "date_display": date_str,
        "date_published": date_iso,
    }


def build_claimreview(v: dict, canonical: str) -> dict:
    """Build Schema.org ClaimReview and BreadcrumbList JSON-LD structure."""
    return {
        "@context": "https://schema.org",
        "@graph": [
            {
                "@type": "ClaimReview",
                "url": canonical,
                "datePublished": v["date_published"],
                "claimReviewed": v["claim"],
                "reviewRating": {
                    "@type": "Rating",
                    "ratingValue": v["rating_value"],
                    "bestRating": 5,
                    "worstRating": 1,
                    "alternateName": v["verdict_label"],
                },
                "itemReviewed": {
                    "@type": "Claim",
                    "name": v["claim"],
                    "datePublished": v["date_published"],
                    "appearance": {
                        "@type": "CreativeWork",
                        "url": canonical,
                    },
                    "author": {
                        "@type": "Organization",
                        "name": "Public News & Social Media Disputed Claims",
                    },
                },
                "author": {
                    "@type": "NewsMediaOrganization",
                    "name": "Truth Mirror",
                    "url": CANONICAL_DOMAIN,
                },
                "publisher": {
                    "@type": "NewsMediaOrganization",
                    "name": "Truth Mirror",
                    "url": CANONICAL_DOMAIN,
                },
            },
            {
                "@type": "BreadcrumbList",
                "itemListElement": [
                    {
                        "@type": "ListItem",
                        "position": 1,
                        "name": "Home",
                        "item": f"{CANONICAL_DOMAIN}/",
                    },
                    {
                        "@type": "ListItem",
                        "position": 2,
                        "name": "Claim Analyses",
                        "item": f"{CANONICAL_DOMAIN}/claim/",
                    },
                    {
                        "@type": "ListItem",
                        "position": 3,
                        "name": v["claim"],
                        "item": canonical,
                    },
                ],
            },
        ],
    }


def render_claim_html(view: dict, canonical_url: str, json_ld_str: str, is_expired: bool) -> str:
    escaped_claim = html.escape(view["claim"])
    escaped_verdict = html.escape(view["verdict_label"])
    escaped_one_line = html.escape(view["one_line_verdict"])
    escaped_true = html.escape(view["what_is_true"])
    escaped_false = html.escape(view["what_is_false"])
    escaped_unclear = html.escape(view["what_is_unclear"])
    escaped_reasoning = html.escape(view["full_reasoning"])
    encoded_claim = urllib.parse.quote_plus(view["claim"])
    robots_content = (
        "noindex, follow"
        if is_expired
        else "index, follow, max-snippet:-1, max-image-preview:large, max-video-preview:-1"
    )
    published_time = html.escape(view.get("date_published") or "")

    v_upper = str(view["verdict"]).upper()
    if "SUPPORTED" in v_upper and "PARTIALLY" not in v_upper:
        badge_style = "background: #22c55e; color: #0b0f17; border: 1px solid rgba(74, 222, 128, 0.4); box-shadow: 0 0 20px rgba(34, 197, 94, 0.55), 0 0 35px rgba(34, 197, 94, 0.25);"
    elif "PARTIALLY" in v_upper:
        badge_style = "background: #eab308; color: #0b0f17; border: 1px solid rgba(254, 240, 138, 0.4); box-shadow: 0 0 20px rgba(234, 179, 8, 0.55), 0 0 35px rgba(234, 179, 8, 0.25);"
    elif "CONTRADICTED" in v_upper:
        badge_style = "background: #ef4444; color: #ffffff; border: 1px solid rgba(248, 113, 113, 0.4); box-shadow: 0 0 20px rgba(239, 68, 68, 0.55), 0 0 35px rgba(239, 68, 68, 0.25);"
    else:
        badge_style = "background: #64748b; color: #ffffff; border: 1px solid rgba(148, 163, 184, 0.4); box-shadow: 0 0 15px rgba(100, 116, 139, 0.35);"

    banner_html = ""
    if is_expired:
        banner_html = f"""
        <div class="archived-banner" style="background: rgba(234, 179, 8, 0.12); border: 1px solid rgba(234, 179, 8, 0.35); color: #fde047; padding: 1rem 1.25rem; border-radius: 10px; margin-bottom: 1.75rem; font-size: 0.95rem; line-height: 1.5; backdrop-filter: blur(12px);">
            <strong style="color: #facc15;">Archived Analysis Snapshot:</strong> This fact-check was analyzed on {html.escape(view["date_display"])}. Coverage and facts may have evolved since this automated snapshot was generated.
        </div>
        """

    sources_rows = []
    for s in view["source_analyses"]:
        name = html.escape(s.get("source_name") or s.get("source_title") or s.get("publisher") or "Unknown")
        raw_stance = str(s.get("stance") or "")
        stance = html.escape(raw_stance.capitalize()) if raw_stance else "-"
        summary = html.escape(s.get("summary") or s.get("excerpt") or "-")
        url = s.get("url") or s.get("url_or_id") or ""
        link_html = f'<a href="{html.escape(url)}" target="_blank" rel="noopener noreferrer" style="color: var(--accent-cyan); text-decoration: none; font-weight: 500;">View Source</a>' if url else "-"

        stance_lower = raw_stance.lower()
        if "support" in stance_lower:
            stance_cls = "stance-pill stance-support"
        elif "contradict" in stance_lower:
            stance_cls = "stance-pill stance-contradict"
        else:
            stance_cls = "stance-pill stance-neutral"

        sources_rows.append(
            f"<tr><td class='source-name'>{name}</td><td><span class='{stance_cls}'>{stance}</span></td><td>{summary}</td><td>{link_html}</td></tr>"
        )
    sources_table_html = ""
    if sources_rows:
        sources_table_html = f"""
        <section class="sources-section" style="margin-top: 2rem;">
            <h2 class="sources-heading">Sources</h2>
            <div class="table-container">
                <table class="sources-table">
                    <thead>
                        <tr>
                            <th style="width: 25%;">Source</th>
                            <th style="width: 18%;">Stance</th>
                            <th style="width: 45%;">Summary</th>
                            <th style="width: 12%;">Link</th>
                        </tr>
                    </thead>
                    <tbody>
                        {''.join(sources_rows)}
                    </tbody>
                </table>
            </div>
        </section>
        """

    hidden_html = ""
    if view["hidden_stories"]:
        hidden_items = []
        for h in view["hidden_stories"]:
            t = html.escape(h.get("title") or "")
            e = html.escape(h.get("explanation") or h.get("summary") or "")
            hidden_items.append(f"<li style='margin-bottom: 0.5rem;'><strong style='color: #f1f5f9;'>{t}:</strong> {e}</li>")
        hidden_html = f"""
        <section class="hidden-stories-section" style="margin-top: 2rem; background: rgba(5, 7, 12, 0.6); border: 1px solid rgba(6, 182, 212, 0.14); padding: 1.25rem; border-radius: 12px;">
            <h2 style="font-size: 1.05rem; color: #f1f5f9; font-weight: 700; margin-bottom: 0.6rem; letter-spacing: -0.01em;">Omitted / Hidden Narratives</h2>
            <ul style="padding-left: 1.25rem; color: #cbd5e1; font-size: 0.92rem; line-height: 1.6;">
                {''.join(hidden_items)}
            </ul>
        </section>
        """

    findings_html = ""
    if escaped_true or escaped_false or escaped_unclear:
        findings_html = f"""
        <section class="findings-section" style="margin-top: 1.5rem; display: grid; gap: 0.9rem;">
            {f'<div style="background: rgba(34, 197, 94, 0.08); border-left: 3.5px solid #22c55e; padding: 0.85rem 1.15rem; border-radius: 6px;"><strong style="color: #4ade80; display: block; margin-bottom: 0.25rem; font-size: 0.82rem; letter-spacing: 0.05em; text-transform: uppercase;">Verified Facts</strong> <span style="color: #e2e8f0; font-size: 0.95rem; line-height: 1.5;">{escaped_true}</span></div>' if escaped_true else ''}
            {f'<div style="background: rgba(239, 68, 68, 0.08); border-left: 3.5px solid #ef4444; padding: 0.85rem 1.15rem; border-radius: 6px;"><strong style="color: #f87171; display: block; margin-bottom: 0.25rem; font-size: 0.82rem; letter-spacing: 0.05em; text-transform: uppercase;">Disproven / Unevidenced</strong> <span style="color: #e2e8f0; font-size: 0.95rem; line-height: 1.5;">{escaped_false}</span></div>' if escaped_false else ''}
            {f'<div style="background: rgba(148, 163, 184, 0.08); border-left: 3.5px solid #94a3b8; padding: 0.85rem 1.15rem; border-radius: 6px;"><strong style="color: #cbd5e1; display: block; margin-bottom: 0.25rem; font-size: 0.82rem; letter-spacing: 0.05em; text-transform: uppercase;">Unclear / Disputed Nuances</strong> <span style="color: #e2e8f0; font-size: 0.95rem; line-height: 1.5;">{escaped_unclear}</span></div>' if escaped_unclear else ''}
        </section>
        """

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{escaped_claim} - Truth Mirror Fact Check</title>
    <meta name="description" content="Truth Mirror fact check analysis of: {escaped_claim}. Verdict: {escaped_verdict}. {escaped_one_line}">
    <meta name="robots" content="{robots_content}">
    <meta name="theme-color" content="#0d1117">
    <link rel="canonical" href="{canonical_url}">
    <meta property="og:type" content="article">
    <meta property="og:site_name" content="Truth Mirror">
    <meta property="og:url" content="{canonical_url}">
    <meta property="og:title" content="{escaped_claim} - Fact Check">
    <meta property="og:description" content="Verdict: {escaped_verdict}. {escaped_one_line}">
    <meta property="og:image" content="{CANONICAL_DOMAIN}/static/og/truth-mirror-og.png">
    <meta property="og:image:width" content="1200">
    <meta property="og:image:height" content="630">
    <meta property="article:published_time" content="{published_time}">
    <meta property="article:author" content="Truth Mirror">
    <meta property="article:section" content="Geopolitics">
    <meta name="twitter:card" content="summary_large_image">
    <meta name="twitter:title" content="{escaped_claim} - Fact Check">
    <meta name="twitter:description" content="Verdict: {escaped_verdict}. {escaped_one_line}">
    <meta name="twitter:image" content="{CANONICAL_DOMAIN}/static/og/truth-mirror-og.png">
    <script type="application/ld+json">
{json_ld_str}
    </script>
    <link rel="dns-prefetch" href="https://fonts.googleapis.com">
    <link rel="dns-prefetch" href="https://fonts.gstatic.com">
    <link rel="preconnect" href="https://fonts.googleapis.com">
    <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
    <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap" rel="stylesheet">
    <style>
        :root {{
            --bg-color: #05070a;
            --card-bg: rgba(8, 10, 16, 0.92);
            --card-border: rgba(6, 182, 212, 0.18);
            --text-main: #f8fafc;
            --text-muted: #94a3b8;
            --text-dim: #64748b;
            --accent-teal: #06B6D4;
            --accent-cyan: #38bdf8;
            --accent-blue: #0284c7;
        }}
        * {{ box-sizing: border-box; margin: 0; padding: 0; }}
        body {{
            background-color: var(--bg-color);
            background-image: 
                radial-gradient(circle at 50% -10%, rgba(6, 182, 212, 0.12) 0%, transparent 55%),
                linear-gradient(to bottom, #05070a 0%, #030406 100%);
            color: var(--text-main);
            font-family: 'Inter', -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
            min-height: 100vh;
            display: flex;
            flex-direction: column;
            align-items: center;
            padding: 2.5rem 1.5rem;
            position: relative;
        }}
        body::before {{
            content: "";
            position: fixed;
            top: 0; left: 0; right: 0; bottom: 0;
            background-size: 44px 44px;
            background-image: 
                linear-gradient(to right, rgba(255, 255, 255, 0.015) 1px, transparent 1px),
                linear-gradient(to bottom, rgba(255, 255, 255, 0.015) 1px, transparent 1px);
            pointer-events: none;
            z-index: 0;
        }}
        .wrapper {{
            width: 100%;
            max-width: 880px;
            position: relative;
            z-index: 1;
        }}
        header {{
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin-bottom: 2rem;
            padding-bottom: 1.1rem;
            border-bottom: 1px solid rgba(255, 255, 255, 0.06);
        }}
        .brand-logo {{
            font-size: 1.4rem;
            font-weight: 800;
            letter-spacing: 0.08em;
            color: #ffffff;
            text-decoration: none;
            display: inline-flex;
            align-items: center;
        }}
        .brand-logo span {{
            color: var(--accent-teal);
            margin-left: 1px;
            text-shadow: 0 0 16px rgba(6, 182, 212, 0.5);
        }}
        .meta-tagline {{
            font-size: 0.86rem;
            color: var(--text-muted);
            letter-spacing: 0.03em;
            font-weight: 500;
        }}
        .card-container {{
            position: relative;
        }}
        .card-ambient-glow {{
            position: absolute;
            inset: -2px;
            background: linear-gradient(135deg, rgba(6, 182, 212, 0.15) 0%, transparent 50%, rgba(6, 182, 212, 0.12) 100%);
            border-radius: 20px;
            filter: blur(16px);
            opacity: 0.35;
            z-index: 0;
            pointer-events: none;
            animation: settleGlow 1.8s ease-out forwards;
        }}
        @keyframes settleGlow {{
            0% {{ opacity: 0.6; filter: blur(12px); }}
            100% {{ opacity: 0.25; filter: blur(20px); }}
        }}
        .glass-card {{
            position: relative;
            z-index: 1;
            background: var(--card-bg);
            backdrop-filter: blur(24px);
            -webkit-backdrop-filter: blur(24px);
            border: 1px solid var(--card-border);
            border-radius: 18px;
            padding: 2.5rem;
            box-shadow: 
                0 24px 70px rgba(0, 0, 0, 0.75),
                0 0 20px rgba(6, 182, 212, 0.06),
                inset 0 1px 0 rgba(255, 255, 255, 0.08);
            overflow: hidden;
            animation: settleCard 1.8s ease-out forwards;
        }}
        @keyframes settleCard {{
            0% {{
                background: rgba(12, 17, 30, 0.75);
                box-shadow: 0 24px 70px rgba(0, 0, 0, 0.7), 0 0 40px rgba(6, 182, 212, 0.15);
            }}
            100% {{
                background: rgba(8, 10, 16, 0.92);
                box-shadow: 0 24px 70px rgba(0, 0, 0, 0.8), 0 0 16px rgba(6, 182, 212, 0.06);
            }}
        }}
        .glass-card::before {{
            content: "";
            position: absolute;
            top: 0;
            left: 18%;
            right: 18%;
            height: 1.5px;
            background: linear-gradient(90deg, transparent 0%, #06B6D4 50%, transparent 100%);
            box-shadow: 0 0 10px rgba(6, 182, 212, 0.6);
        }}
        .claim-title {{
            font-size: 1.85rem;
            font-weight: 700;
            color: #ffffff;
            line-height: 1.3;
            margin-bottom: 1.25rem;
            letter-spacing: -0.015em;
        }}
        .verdict-bar {{
            display: flex;
            flex-wrap: wrap;
            align-items: center;
            gap: 1.15rem;
            margin-bottom: 1.5rem;
        }}
        .verdict-badge {{
            display: inline-flex;
            align-items: center;
            {badge_style}
            font-size: 0.82rem;
            font-weight: 800;
            letter-spacing: 0.06em;
            padding: 0.42rem 0.95rem;
            border-radius: 6px;
            text-transform: uppercase;
            text-shadow: 0 1px 1px rgba(0, 0, 0, 0.2);
        }}
        .meta-stat {{
            font-size: 0.88rem;
            color: var(--text-muted);
        }}
        .meta-stat strong {{
            color: var(--text-main);
            font-weight: 600;
        }}
        .summary-box {{
            background: rgba(255, 255, 255, 0.02);
            border: 1px solid rgba(255, 255, 255, 0.05);
            border-left: 3.5px solid var(--accent-teal);
            border-radius: 8px;
            padding: 1.15rem 1.35rem;
            margin-bottom: 2.25rem;
            font-size: 1.05rem;
            line-height: 1.6;
            color: #e2e8f0;
        }}
        .sources-heading {{
            font-size: 1.15rem;
            font-weight: 700;
            color: #ffffff;
            margin-bottom: 1rem;
            letter-spacing: -0.01em;
        }}
        .table-container {{
            width: 100%;
            border: 1px solid rgba(255, 255, 255, 0.05);
            background: rgba(5, 7, 12, 0.6);
            border-radius: 12px;
            overflow: hidden;
            margin-bottom: 2.4rem;
        }}
        .sources-table {{
            width: 100%;
            border-collapse: collapse;
            text-align: left;
            font-size: 0.92rem;
        }}
        .sources-table th {{
            padding: 0.85rem 1.1rem;
            font-size: 0.74rem;
            font-weight: 700;
            letter-spacing: 0.08em;
            text-transform: uppercase;
            color: var(--text-dim);
            background: rgba(255, 255, 255, 0.02);
            border-bottom: 1px solid rgba(255, 255, 255, 0.05);
        }}
        .sources-table td {{
            padding: 1rem 1.1rem;
            border-bottom: 1px solid rgba(255, 255, 255, 0.03);
            color: var(--text-muted);
            vertical-align: middle;
        }}
        .sources-table tr:last-child td {{
            border-bottom: none;
        }}
        .source-name {{
            color: #ffffff;
            font-weight: 600;
        }}
        .stance-pill {{
            display: inline-flex;
            align-items: center;
            padding: 0.28rem 0.75rem;
            border-radius: 6px;
            font-size: 0.78rem;
            font-weight: 700;
            letter-spacing: 0.04em;
            text-transform: uppercase;
        }}
        .stance-support {{
            color: #4ade80;
            background: rgba(34, 197, 94, 0.12);
            border: 1px solid rgba(34, 197, 94, 0.35);
            box-shadow: 0 0 10px rgba(34, 197, 94, 0.15);
        }}
        .stance-contradict {{
            color: #f87171;
            background: rgba(239, 68, 68, 0.12);
            border: 1px solid rgba(239, 68, 68, 0.35);
            box-shadow: 0 0 10px rgba(239, 68, 68, 0.15);
        }}
        .stance-neutral {{
            color: #facc15;
            background: rgba(234, 179, 8, 0.12);
            border: 1px solid rgba(234, 179, 8, 0.35);
            box-shadow: 0 0 10px rgba(234, 179, 8, 0.15);
        }}
        .cta-wrap {{
            display: flex;
            justify-content: center;
            margin-top: 0.5rem;
        }}
        .btn-workspace-wrap {{
            position: relative;
            display: inline-flex;
            border-radius: 999px;
            padding: 1.5px;
            overflow: hidden;
            box-shadow: 
                0 6px 20px rgba(0, 0, 0, 0.5),
                0 0 20px rgba(6, 182, 212, 0.18);
        }}
        .btn-workspace-wrap::before {{
            content: "";
            position: absolute;
            width: 250%;
            height: 250%;
            top: -75%;
            left: -75%;
            background: conic-gradient(
                from 0deg,
                transparent 0deg,
                transparent 65deg,
                rgba(6, 182, 212, 0.2) 100deg,
                #06B6D4 140deg,
                #38bdf8 170deg,
                rgba(255, 255, 255, 0.95) 180deg,
                #38bdf8 190deg,
                #06B6D4 220deg,
                rgba(6, 182, 212, 0.2) 260deg,
                transparent 300deg,
                transparent 360deg
            );
            animation: rotateBorder 3.5s linear infinite;
        }}
        @keyframes rotateBorder {{
            0% {{ transform: rotate(0deg); }}
            100% {{ transform: rotate(360deg); }}
        }}
        .btn-workspace {{
            position: relative;
            z-index: 1;
            display: inline-flex;
            align-items: center;
            gap: 0.75rem;
            background: rgba(7, 9, 15, 0.94);
            color: #f8fafc;
            font-family: inherit;
            font-size: 0.94rem;
            font-weight: 600;
            letter-spacing: 0.02em;
            padding: 0.85rem 2.1rem;
            border-radius: 999px;
            text-decoration: none;
            backdrop-filter: blur(16px);
            -webkit-backdrop-filter: blur(16px);
            transition: all 0.25s ease;
            cursor: pointer;
        }}
        .btn-dot {{
            width: 7px;
            height: 7px;
            border-radius: 50%;
            background: var(--accent-teal);
            box-shadow: 0 0 10px rgba(6, 182, 212, 0.9);
        }}
        .btn-workspace:hover {{
            background: rgba(11, 15, 24, 0.98);
            color: #ffffff;
        }}
    </style>
</head>
<body>
    <div class="wrapper">
        <header>
            <a href="/" class="brand-logo">
                TRUTH<span>MIRROR</span>
            </a>
            <span class="meta-tagline">Geopolitical Intelligence Engine</span>
        </header>

        {banner_html}

        <div class="card-container">
            <div class="card-ambient-glow"></div>
            <article class="glass-card">
                <h1 class="claim-title">{escaped_claim}</h1>

                <div class="verdict-bar">
                    <span class="verdict-badge">{escaped_verdict}</span>
                    <span class="meta-stat">Confidence: <strong>{view['confidence_pct']}%</strong> ({view['confidence_label']})</span>
                    <span class="meta-stat">Analyzed: <strong>{html.escape(view['date_display'])}</strong></span>
                </div>

                {f'<div class="summary-box">{escaped_one_line}</div>' if escaped_one_line else ''}

                {findings_html}

                {f'<div style="margin-top: 1.5rem; color: #cbd5e1; font-size: 0.96rem; line-height: 1.6;"><p>{escaped_reasoning}</p></div>' if escaped_reasoning else ''}

                {sources_table_html}

                {hidden_html}

                <div class="cta-wrap">
                    <div class="btn-workspace-wrap">
                        <a href="/app?claim={encoded_claim}&amp;is_cached=1" class="btn-workspace">
                            <span class="btn-dot"></span>
                            Open in Truth Mirror
                        </a>
                    </div>
                </div>
            </article>
        </div>
    </div>
</body>
</html>"""


@seo_bp.route("/robots.txt")
def robots_txt():
    p = SEO_DIR / "robots.txt"
    if p.exists():
        return Response(p.read_text(encoding="utf-8"), mimetype="text/plain; charset=utf-8")
    return Response("User-agent: *\nAllow: /\n", mimetype="text/plain; charset=utf-8")


@seo_bp.route("/llms.txt")
def llms_txt():
    p = SEO_DIR / "llms.txt"
    if p.exists():
        return Response(p.read_text(encoding="utf-8"), mimetype="text/plain; charset=utf-8")
    return Response("LLM manifest not found", status=404, mimetype="text/plain; charset=utf-8")


@seo_bp.route("/llms-full.txt")
def llms_full_txt():
    p = SEO_DIR / "llms-full.txt"
    if p.exists():
        return Response(p.read_text(encoding="utf-8"), mimetype="text/plain; charset=utf-8")
    return Response("LLM full manifest not found", status=404, mimetype="text/plain; charset=utf-8")


@seo_bp.route("/help")
def help_page():
    p = STATIC_DIR / "help.html"
    if p.exists():
        return Response(p.read_text(encoding="utf-8"), mimetype="text/html; charset=utf-8")
    return Response("Help page not found", status=404, mimetype="text/html; charset=utf-8")


@seo_bp.route("/privacy")
def privacy_page():
    p = STATIC_DIR / "privacy.html"
    if p.exists():
        return Response(p.read_text(encoding="utf-8"), mimetype="text/html; charset=utf-8")
    return Response("Privacy policy not found", status=404, mimetype="text/html; charset=utf-8")


@seo_bp.route("/sitemap.xml")
def sitemap_xml():
    conn = get_db_conn()
    try:
        cursor = conn.execute(
            """
            SELECT key, data, timestamp, expires_at, claim_id
            FROM result_cache
            ORDER BY timestamp DESC
            LIMIT 1000
            """
        )
        rows = cursor.fetchall()
    finally:
        conn.close()

    static_urls = [
        ("https://truth-mirror.net/", "daily", "1.0"),
        ("https://truth-mirror.net/app", "daily", "0.9"),
        ("https://truth-mirror.net/help", "weekly", "0.7"),
        ("https://truth-mirror.net/privacy", "monthly", "0.5"),
    ]

    urls_xml = []
    for loc, changefreq, priority in static_urls:
        urls_xml.append(
            f"  <url>\n    <loc>{html.escape(loc)}</loc>\n    <changefreq>{changefreq}</changefreq>\n    <priority>{priority}</priority>\n  </url>"
        )

    for row in rows:
        key, data_raw, ts, exp, cid = row
        try:
            d = json.loads(data_raw) if data_raw else {}
        except Exception:
            continue
        claim_text = d.get("original_claim") or d.get("claim") or key
        slug = slugify(claim_text)
        claim_ref = f"{slug}-{cid}" if slug and cid else (cid or slug)
        claim_url = f"https://truth-mirror.net/claim/{claim_ref}"

        lastmod_str = ""
        if ts:
            try:
                lastmod_str = ts.split("T")[0].split(" ")[0]
            except Exception:
                pass

        lastmod_tag = f"\n    <lastmod>{html.escape(lastmod_str)}</lastmod>" if lastmod_str else ""
        urls_xml.append(
            f"  <url>\n    <loc>{html.escape(claim_url)}</loc>{lastmod_tag}\n    <changefreq>weekly</changefreq>\n    <priority>0.8</priority>\n  </url>"
        )

    xml_content = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + "\n".join(urls_xml)
        + "\n</urlset>"
    )
    return Response(xml_content, mimetype="application/xml; charset=utf-8")


@seo_bp.route("/claim")
@seo_bp.route("/claim/")
def claim_index():
    from flask import redirect
    return redirect("/", code=301)


@seo_bp.route("/claim/<path:ref>")
def claim_page(ref: str):
    ref = ref.strip()
    conn = get_db_conn()
    row = None
    try:
        cand_id = ref.rsplit("-", 1)[-1] if "-" in ref else ref
        cursor = conn.execute(
            "SELECT data, timestamp, expires_at, claim_id FROM result_cache WHERE claim_id = ?",
            (cand_id,)
        )
        row = cursor.fetchone()

        if not row:
            cursor = conn.execute(
                "SELECT data, timestamp, expires_at, claim_id FROM result_cache WHERE claim_id = ? OR key = ?",
                (ref, ref)
            )
            row = cursor.fetchone()

        if not row:
            clean_key = re.sub(r"[^\w\s]", "", ref.lower()).strip()
            cursor = conn.execute(
                "SELECT data, timestamp, expires_at, claim_id FROM result_cache WHERE key = ?",
                (clean_key,)
            )
            row = cursor.fetchone()
    finally:
        conn.close()

    if not row:
        resp = Response(
            "<!DOCTYPE html><html><head><title>Claim Analysis Not Found - Truth Mirror</title>"
            "<meta name='robots' content='noindex, nofollow'></head>"
            "<body style='font-family: sans-serif; background: #0f141c; color: #e2e8f0; padding: 2rem;'>"
            "<h1>Claim Analysis Not Found</h1>"
            "<p>The requested fact-check could not be found or has expired.</p>"
            "<p><a href='/' style='color: #38bdf8;'>Return to Truth Mirror</a></p>"
            "</body></html>",
            status=404,
            mimetype="text/html; charset=utf-8"
        )
        resp.headers["X-Robots-Tag"] = "noindex, nofollow"
        return resp

    data_raw, ts, exp, cid = row
    try:
        d = json.loads(data_raw) if data_raw else {}
    except Exception:
        d = {}

    view = build_view(d, timestamp=ts)
    now_iso = datetime.now(timezone.utc).isoformat()
    is_expired = bool(exp and exp < now_iso)

    slug = slugify(view["claim"])
    canonical_ref = f"{slug}-{cid}" if slug and cid else (cid or ref)
    canonical_url = f"{CANONICAL_DOMAIN}/claim/{canonical_ref}"

    json_ld = build_claimreview(view, canonical_url)
    json_ld_str = json.dumps(json_ld, indent=2).replace("</", "<\\/")

    html_content = render_claim_html(view, canonical_url, json_ld_str, is_expired)
    return Response(html_content, mimetype="text/html; charset=utf-8")


@seo_bp.after_app_request
def add_seo_headers(response: Response) -> Response:
    """Inject X-Robots-Tag: noindex, nofollow on private or query-duplicated routes."""
    path = request.path
    query = request.query_string.decode("utf-8", errors="ignore")
    if (
        path.startswith("/api/")
        or path == "/api"
        or path == "/admin"
        or path == "/admin/"
        or path == "/login"
        or path == "/login/"
        or path == "/static/login.html"
        or "claim=" in query
    ):
        response.headers["X-Robots-Tag"] = "noindex, nofollow"
    return response
