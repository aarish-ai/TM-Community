"""Script to run 7 diverse claims and log full telemetry tree to JSON."""
import json
import time
import os
import sys
from pathlib import Path
from dataclasses import asdict

# Ensure project root is in sys.path
sys.path.insert(0, str(Path(__file__).parent.parent))

from truth_mirror.geo_orchestrator import GeopoliticalPipeline
from truth_mirror.models import GeopoliticalResult

CLAIMS = [
    # 1. Breaking / Fast-Moving Event (Tests GDELT & RSS)
    "Tensions rise between Poland and Belarus after airspace violation reports near the border.",
    # 2. Historical / Established Territorial Dispute (Tests Wikipedia & Archival)
    "Japan maintains sovereignty over the Kuril Islands claimed by Russia.",
    # 3. Regional / Non-Western Conflict (Tests Non-Western media & regional scrapers)
    "Ethiopia signs a memorandum of understanding with Somaliland regarding access to the port of Berbera.",
    # 4. Complex Multi-Actor Claim (Tests stance detection & narrative clustering)
    "The European Union imposed new maritime sanctions on Iranian shipping lines.",
    # 5. Time-Sensitive Claim with ISO Dates (Tests datetime parsing in ranking.py)
    "In 2024, NATO expanded its military exercise Steadfast Defender across eastern Europe.",
    # 6. Claim Involving Protected/Paywalled Outlets (Tests scraping fallback chain)
    "The United States announced a new bilateral security agreement with Ukraine.",
    # 7. Out-of-Scope / Non-Geopolitical Claim (Tests classification rejection)
    "Drinking green tea three times a day cures arthritis and lowers blood pressure."
]

def run_baseline(output_path: str):
    pipeline = GeopoliticalPipeline()
    results = []
    Path("scratch").mkdir(exist_ok=True)
    
    print(f"Starting baseline run for {len(CLAIMS)} claims. Estimated time: ~50-60 mins.")
    for i, claim in enumerate(CLAIMS, 1):
        print(f"\n[{i}/{len(CLAIMS)}] Running claim: '{claim}'...")
        start_time = time.time()
        result = pipeline.verify(claim)
        elapsed = round(time.time() - start_time, 2)
        print(f"[{i}/{len(CLAIMS)}] Completed in {elapsed}s | Verdict: {result.verdict}")
        
        results.append({
            "index": i,
            "claim": claim,
            "elapsed_seconds": elapsed,
            "result": asdict(result) if hasattr(result, "__dataclass_fields__") else dict(result)
        })
        
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2, ensure_ascii=False)
    print(f"\nBaseline successfully captured and saved to {output_path}")

if __name__ == "__main__":
    out_file = sys.argv[1] if len(sys.argv) > 1 else "scratch/golden_baseline_pre.json"
    run_baseline(out_file)
