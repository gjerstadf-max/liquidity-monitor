#!/usr/bin/env python3
"""Fetch FRED WTREGEN into a *local research cache*, not the database.

Run after regular local daily refresh and before reviewing /api/pressure/v2.
No network call occurs inside FastAPI. No Cloud SQL or production writes.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "data/research/wtre_gen_weekly_average.json"


def main():
    key = os.environ.get("FRED_API_KEY") or dotenv_values(
        str(ROOT.parent / "liquidity-monitor/.env")
    ).get("FRED_API_KEY")
    if not key:
        raise SystemExit("FRED_API_KEY is missing")
    query = urlencode({
        "series_id": "WTREGEN", "api_key": key, "file_type": "json",
        "observation_start": "2017-01-01", "observation_end": datetime.now(timezone.utc).date().isoformat()
    })
    with urlopen("https://api.stlouisfed.org/fred/series/observations?" + query, timeout=60) as resp:
        data = json.load(resp)
    observations = data.get("observations")
    if not observations:
        raise RuntimeError(f"Unexpected WTREGEN result: {str(data)[:200]}")
    converted = {}
    for item in observations:
        if item["value"] == ".":
            continue
        value = float(item["value"]) / 1000.0  # millions -> billions
        if value < 0:
            raise RuntimeError("Negative TGA input")
        converted[item["date"]] = value
    if len(converted) < 300:
        raise RuntimeError("Insufficient weekly historical data")
    payload = {"series_id": "WTREGEN", "units": "billions_usd",
               "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
               "observations": converted}
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    tmp = OUTPUT.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    tmp.replace(OUTPUT)
    print(f"WTREGEN cache written: {OUTPUT}")
    print(f"Weekly observations: {len(converted)}, latest: {max(converted)}")
    print("No SQLite records, existing scoring code, or cloud environment changed.")


if __name__ == "__main__":
    main()
