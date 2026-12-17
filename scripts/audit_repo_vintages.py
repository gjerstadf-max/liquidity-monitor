"""Validate available historical repo reference-rate vintages."""

import csv
import json
import time
import os
import sqlite3
import hashlib
import httpx

from pathlib import Path
from datetime import date, timedelta, datetime, timezone
from decimal import Decimal
from collections import Counter
from dotenv import dotenv_values

key = os.getenv("FRED_API_KEY")

if not key:
    for path in [
        Path(".env"),
        Path("/Users/fgjerstad/liquidity-monitor/.env"),
    ]:
        if path.is_file():
            key = dotenv_values(path).get("FRED_API_KEY")
        if key:
            break

assert key, "Missing FRED API key"

BASE = "https://api.stlouisfed.org/fred"

SERIES = {
    "sofr": ("SOFR", "2019-03-29"),
    "obfr": ("OBFR", "2016-03-02"),
    "tgcr": ("TGCRRATE", "2025-10-17"),
    "bgcr": (None, None),
    "sofr_p25": ("SOFR25", "2019-03-29"),
    "sofr_p75": ("SOFR75", "2019-03-29"),
    "sofr_p99": ("SOFR99", "2019-03-29"),
}

source_path = Path(
    "data/repo_reference_evidence_20261216.json"
)

raw = source_path.read_bytes()

assert hashlib.sha256(raw).hexdigest() == (
    "9a2c52b475d70f7862bff29228d619045629"
    "c234d67de71e60c9e316a60f28a5"
)

source = json.loads(raw)

fields = {
    "": "rate",
    "_p25": "percentile_25",
    "_p75": "percentile_75",
    "_p99": "percentile_99",
}

official = {}

for symbol, records in source["rates"].items():
    for suffix, field in fields.items():
        name = symbol + suffix
        if name in SERIES:
            official[name] = {
                r["observation_date"]: Decimal(str(r[field]))
                for r in records
                if r.get(field) is not None
            }

with open(
    "reports/repo_publication_adjusted_monthly.csv",
    newline="",
) as f:
    assessments = list(csv.DictReader(f))

assert len(assessments) == 95
assert len({r["evaluation_date"] for r in assessments}) == 95

funding_db = Path(
    "data/funding_vintage_evidence_20261216.db"
).resolve()

assert hashlib.sha256(
    funding_db.read_bytes()
).hexdigest() == (
    "33a9f7754db2386f4be9da8aa1fc028eb"
    "8ce74ab8a506ce557d429cf38cf0759"
)

funding = sqlite3.connect(
    funding_db.as_uri() + "?mode=ro",
    uri=True,
)

evidence_db = Path(
    "data/repo_vintage_evidence_20261216.db"
).resolve()

assert evidence_db != Path("data/liquidity.db").resolve()

cache = sqlite3.connect(evidence_db)

with cache:
    cache.execute("""
        CREATE TABLE IF NOT EXISTS vintage_responses (
            series_id TEXT NOT NULL,
            vintage_date TEXT NOT NULL,
            observation_date TEXT NOT NULL,
            retrieved_at TEXT NOT NULL,
            payload TEXT NOT NULL,
            sha256 TEXT NOT NULL,
            PRIMARY KEY (
                series_id,
                vintage_date,
                observation_date
            )
        )
    """)


def checksum(payload):
    return hashlib.sha256(payload.encode()).hexdigest()


def request(client, endpoint, params):

    for attempt in range(5):

        time.sleep(0.65)

        try:
            response = client.get(
                f"{BASE}/{endpoint}",
                params={
                    **params,
                    "api_key": key,
                    "file_type": "json",
                },
            )

            if response.is_success:
                return response.json()

            if response.status_code not in (
                429, 500, 502, 503, 504
            ):
                raise RuntimeError(
                    f"FRED HTTP {response.status_code}"
                )

        except httpx.RequestError:
            pass

        time.sleep(2 ** attempt)

    raise RuntimeError(
        "FRED request failed after retries"
    )


def fetch_value(client, series_id, vintage, anchor):

    identifiers = (
        series_id, vintage, anchor
    )

    stored = cache.execute("""
        SELECT payload, sha256
        FROM vintage_responses
        WHERE series_id = ?
          AND vintage_date = ?
          AND observation_date = ?
    """, identifiers).fetchone()

    if stored:
        payload, digest = stored
        assert checksum(payload) == digest
        result = json.loads(payload)

    else:
        result = request(
            client,
            "series/observations",
            {
                "series_id": series_id,
                "realtime_start": vintage,
                "realtime_end": vintage,
                "observation_start": anchor,
                "observation_end": anchor,
                "units": "lin",
            },
        )

        payload = json.dumps(
            result,
            sort_keys=True,
            separators=(",", ":"),
        )

        with cache:
            cache.execute("""
                INSERT INTO vintage_responses
                VALUES (?, ?, ?, ?, ?, ?)
            """, (
                *identifiers,
                datetime.now(timezone.utc).isoformat(),
                payload,
                checksum(payload),
            ))

    rows = result.get("observations", [])

    for row in rows:
        if row["date"] == anchor:
            if row["value"] not in ("", "."):
                return Decimal(row["value"])

    return None


def cached_sofr(vintage, anchor):

    stored = funding.execute("""
        SELECT payload, sha256
        FROM snapshots
        WHERE snapshot_key = ?
    """, (vintage,)).fetchone()

    if stored is None:
        return None

    payload, digest = stored

    assert checksum(payload) == digest

    value = json.loads(payload)["SOFR"].get(anchor)

    return Decimal(value) if value is not None else None


results = []

with httpx.Client(timeout=60) as client:

    # Verify the currently reported source units.

    for symbol, (series_id, first) in SERIES.items():

        if series_id is None:
            continue

        metadata = request(
            client,
            "series",
            {"series_id": series_id},
        )["seriess"][0]

        print(
            series_id,
            metadata["title"],
            metadata["units"],
        )

        assert metadata["units"].lower() == "percent"

    for i, assessment in enumerate(assessments, 1):

        day = date.fromisoformat(
            assessment["evaluation_date"]
        )

        for model, vintage in [
            ("E", str(day - timedelta(days=1))),
            ("F", str(day)),
        ]:

            anchor = assessment[
                f"{model}_observation_date"
            ]

            assert assessment[
                f"{model}_status"
            ] == "available"

            for symbol, (series_id, first) in SERIES.items():

                expected = official[symbol][anchor]

                row = {
                    "evaluation_date": str(day),
                    "model": model,
                    "vintage_date": vintage,
                    "observation_date": anchor,
                    "symbol": symbol,
                    "fred_series_id": series_id,
                    "official_value": str(expected),
                    "vintage_value": "",
                    "difference": "",
                }

                if series_id is None:

                    row["status"] = "archive_unconfirmed"

                elif vintage < first:

                    row["status"] = "before_archive_start"

                else:

                    if symbol == "sofr":
                        value = cached_sofr(
                            vintage, anchor
                        )
                    else:
                        value = fetch_value(
                            client,
                            series_id,
                            vintage,
                            anchor,
                        )

                    if value is None:

                        row["status"] = "value_unavailable"

                    else:

                        difference = value - expected

                        row["vintage_value"] = str(value)
                        row["difference"] = str(difference)

                        row["status"] = (
                            "exact_match"
                            if difference == 0
                            else "value_difference"
                        )

                results.append(row)

        print(
            f"[{i}/95] {day}",
            dict(Counter(
                r["status"]
                for r in results
            )),
            flush=True,
        )

report = Path(
    "reports/repo_vintage_audit.csv"
)

with report.open("w", newline="") as f:

    writer = csv.DictWriter(
        f, fieldnames=list(results[0])
    )

    writer.writeheader()
    writer.writerows(results)

print("\n=== VINTAGE AUDIT SUMMARY ===")
print("Total comparisons:", len(results))

for status, count in Counter(
    r["status"] for r in results
).items():
    print(status, count)

print("\n=== RESULTS BY SERIES ===")

for symbol in SERIES:

    print(
        symbol,
        dict(Counter(
            r["status"]
            for r in results
            if r["symbol"] == symbol
        )),
    )

print("\n=== VALUE DIFFERENCES ===")

for row in results:
    if row["status"] == "value_difference":
        print(row)

integrity = cache.execute(
    "PRAGMA quick_check"
).fetchone()[0]

assert integrity == "ok"

funding.close()
cache.close()

print("\nEvidence database:", evidence_db)
print("Database integrity:", integrity)
print("Report:", report)
print("Original database writes: NONE")
print("Production changes: NONE")
