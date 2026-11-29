"""
Truth Mirror - Automated Claim Seeding Script
=============================================
This script seeds 25 curated high-interest geopolitical claims into the Truth Mirror
result cache. Once processed, these claims immediately appear in sitemap.xml and
generate rich, permanent SEO pages (/claim/<slug>) with Schema.org ClaimReview markup.

Usage:
    python scripts/seed_claims.py [--delay SECONDS] [--limit COUNT]
"""

import argparse
import sys
import time
from pathlib import Path

# Ensure project root is in sys.path
BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

# High-interest, high-search-intent geopolitical claims across regions
CURATED_CLAIMS = [
    # Global Economy & Alliances
    "BRICS alliance is launching a gold-backed currency to replace the US Dollar in international trade",
    "United States secondary sanctions completely halt Russian oil exports to India and China",
    "Saudi Arabia formally ended its 50-year petrodollar agreement with the United States",
    "European Union carbon border adjustment mechanism imposes direct tariffs on developing nation exports",
    "De-dollarization has reduced the US dollar share of global central bank reserves below fifty percent",

    # Asia-Pacific & Geopolitics
    "Taiwan Strait is officially recognized as international waters under the UN Convention on the Law of the Sea",
    "China has completed construction of a dedicated military naval base in Ream Cambodia",
    "United States export controls have successfully blocked China from producing sub-7nm semiconductors",
    "AUKUS nuclear submarine pact violates the international nuclear non-proliferation treaty",
    "North Korea deployed active combat troops to assist Russian military operations in Eastern Europe",

    # Middle East & North Africa
    "Houthi maritime blockade in the Red Sea has reduced Suez Canal commercial shipping volume by over fifty percent",
    "International Court of Justice ruled that Israel must immediately halt military operations in Rafah",
    "Iran has enriched sufficient weapons-grade uranium to assemble multiple operational nuclear warheads",
    "Abraham Accords normalizations between Israel and Arab states have been permanently terminated",
    "Turkey applied for full formal membership in the BRICS economic bloc",

    # Eastern Europe & NATO
    "NATO officially promised Ukraine rapid accelerated membership at the Washington Summit",
    "Nord Stream pipeline explosions were officially attributed to an independent Ukrainian diving team",
    "European Union confiscated frozen Russian sovereign central bank assets to finance Ukrainian defense",
    "Hungary blocked European Union collective financial aid packages for Ukraine",
    "Finland and Sweden NATO accession doubled the direct border length between NATO and Russia",

    # Latin America & Africa
    "African Union granted permanent member status in the G20 global economic forum",
    "Niger Burkina Faso and Mali formed the Alliance of Sahel States and severed military ties with France",
    "Argentina officially rejected its invitation to join the expanded BRICS bloc under President Milei",
    "Guyana and Venezuela agreed to peaceful resolution over the disputed oil-rich Essequibo region",
    "Panama Canal daily ship transits were cut by thirty percent due to severe regional drought restrictions"
]

def seed(limit: int = len(CURATED_CLAIMS), delay: float = 3.0):
    print(f"=== Starting Truth Mirror Curated Claim Seeding ===")
    print(f"Total claims available: {len(CURATED_CLAIMS)}")
    print(f"Target count to process: {limit}")
    print(f"Delay between queries: {delay}s\n")

    try:
        from truth_mirror.caching import EvidenceCache
        from truth_mirror.geo_orchestrator import GeopoliticalPipeline
        orchestrator = GeopoliticalPipeline()
    except Exception as e:
        print(f"[ERROR] Failed to initialize GeopoliticalPipeline: {e}")
        print("Ensure all dependencies and virtual environment are activated.")
        return

    success_count = 0
    skipped_count = 0

    for i, claim in enumerate(CURATED_CLAIMS[:limit], 1):
        print(f"[{i}/{limit}] Checking claim: \"{claim}\"")
        try:
            # Check if already cached using the pipeline's exact normalizer
            cache_key = EvidenceCache.normalize_claim_key(claim)
            cached = orchestrator._result_cache.get_result(cache_key)
            if cached:
                print(f"   -> Already in cache. Skipping to save API quota.")
                skipped_count += 1
                continue

            print(f"   -> Verifying with pipeline (gathering sources & AI verdict)...")
            res = orchestrator.verify(claim)
            verdict = getattr(res, "verdict", "UNCLEAR")
            sources_count = len(getattr(res, "source_analyses", []) or [])
            print(f"   -> Complete! Verdict: {verdict} | Sources: {sources_count}")
            success_count += 1

            if i < limit:
                time.sleep(delay)

        except Exception as err:
            print(f"   -> [FAILED]: {err}")

    print("\n=== Seeding Finished ===")
    print(f"Newly processed: {success_count}")
    print(f"Already cached:  {skipped_count}")
    print("All cached claims are now live at /sitemap.xml and accessible via /claim/<slug>-<claim_id>!")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Seed Truth Mirror result cache for SEO")
    parser.add_argument("--limit", type=int, default=len(CURATED_CLAIMS), help="Number of claims to seed")
    parser.add_argument("--delay", type=float, default=2.0, help="Seconds to wait between calls")
    args = parser.parse_args()

    seed(limit=args.limit, delay=args.delay)
