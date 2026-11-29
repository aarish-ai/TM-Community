"""
Truth Mirror - Daily Automated News Claim Seeding Cron
======================================================
This script pulls top breaking international headlines from an RSS feed (e.g., Google News World),
filters for geopolitical statements, verifies them via Truth Mirror's pipeline, and seeds
fresh pages into the database and sitemap.

Schedule via cron (Linux/VPS) or Windows Task Scheduler:
    # Run every day at 06:00 UTC:
    0 6 * * * cd /path/to/Truth\ Mirror && venv/bin/python scripts/daily_news_seed.py --limit 3 >> /var/log/tm_daily_seed.log 2>&1
"""

import argparse
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path
import urllib.request

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

# High quality international feeds with geopolitical focus
RSS_FEEDS = [
    "https://news.google.com/rss/search?q=geopolitics+OR+sanctions+OR+NATO+OR+BRICS+OR+treaty+OR+diplomacy+when:2d&hl=en-US&gl=US&ceid=US:en",
]

def fetch_top_headlines(max_items: int = 5) -> list[str]:
    """Fetch recent world headlines from Google News RSS."""
    headlines = []
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) TruthMirrorBot/1.0"}

    for feed_url in RSS_FEEDS:
        try:
            req = urllib.request.Request(feed_url, headers=headers)
            with urllib.request.urlopen(req, timeout=10) as resp:
                xml_data = resp.read()
                root = ET.fromstring(xml_data)
                for item in root.findall(".//item"):
                    title = item.findtext("title", "").strip()
                    # Strip source name at end (e.g., "Headline - Reuters")
                    if " - " in title:
                        title = title.rsplit(" - ", 1)[0].strip()
                    if title and len(title) > 25 and title not in headlines:
                        headlines.append(title)
                    if len(headlines) >= max_items:
                        break
        except Exception as e:
            print(f"[WARN] Failed to fetch feed {feed_url}: {e}")

    return headlines

def run_daily_seed(max_claims: int = 3, delay: float = 3.0):
    print("=== Truth Mirror Daily News Auto-Seeder ===")
    headlines = fetch_top_headlines(max_items=max_claims * 2)
    if not headlines:
        print("[ERROR] No headlines retrieved. Exiting.")
        return

    try:
        from truth_mirror.caching import EvidenceCache
        from truth_mirror.geo_orchestrator import GeopoliticalPipeline
        orchestrator = GeopoliticalPipeline()
    except Exception as e:
        print(f"[ERROR] Failed to initialize GeopoliticalPipeline: {e}")
        return

    processed = 0
    for title in headlines:
        if processed >= max_claims:
            break

        cache_key = EvidenceCache.normalize_claim_key(title)
        if orchestrator._result_cache.get_result(cache_key):
            print(f"Skipping already cached: {title[:60]}...")
            continue

        print(f"Verifying breaking headline: \"{title}\"")
        try:
            res = orchestrator.verify(title)
            verdict = getattr(res, "verdict", "UNCLEAR")
            sources_count = len(getattr(res, "source_analyses", []) or [])
            print(f"   -> Verdict: {verdict} (Sources: {sources_count})")
            processed += 1
            time.sleep(delay)
        except Exception as err:
            print(f"   -> Verification error: {err}")

    print(f"=== Completed Daily Seed: {processed} new claims indexed ===")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Daily RSS Claim Seeder for Truth Mirror")
    parser.add_argument("--limit", type=int, default=3, help="Max number of new claims to process")
    parser.add_argument("--delay", type=float, default=3.0, help="Seconds to delay between runs")
    args = parser.parse_args()

    run_daily_seed(max_claims=args.limit, delay=args.delay)
