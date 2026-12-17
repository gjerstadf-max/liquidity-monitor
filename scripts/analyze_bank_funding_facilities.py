"""Alternative Federal Reserve bank lending research."""

import os
import json
import time
import hashlib
import httpx
import pandas as pd

from pathlib import Path
from decimal import Decimal
from datetime import datetime, timezone
from dotenv import dotenv_values

from backend.scoring.factors import score_bank_funding

PATH = Path(
    "reports/bank_funding_weekly_pit_research.csv"
)

assert hashlib.sha256(PATH.read_bytes()).hexdigest() == (
    "fcd3b220ca2c26f78157d743e7a2b2712"
    "10febb9f372d9813323bac302d4db61"
)

x = pd.read_csv(PATH)

assert len(x) == 410
assert (x["status"] == "calculated").all()

x = x.loc[
    x["evaluation_date"].between(
        "2023-03-17", "2025-03-28"
    )
].copy()

SERIES = {
    "btfp": "H41RESPPALDKNWW",
    "other_credit": "WLCFOCEL",
}

key = os.environ.get("FRED_API_KEY")

if not key:
    for path in [
        Path(".env"),
        Path.home() / "liquidity-monitor" / ".env",
    ]:
        if path.exists():
            key = dotenv_values(path).get("FRED_API_KEY")
            if key:
                break

assert key, "Missing FRED API key"

CACHE = Path("data/bank_funding_facility_vintages")
CACHE.mkdir(parents=True, exist_ok=True)


def fetch(client, endpoint, **params):

    for attempt in range(5):

        time.sleep(.65)

        try:
            response = client.get(
                f"https://api.stlouisfed.org/fred/{endpoint}",
                params={
                    "api_key": key,
                    "file_type": "json",
                    **params,
                },
            )
        except httpx.RequestError:
            if attempt == 4:
                raise RuntimeError(
                    f"Network failure: {endpoint}"
                ) from None

            time.sleep(2 ** attempt)
            continue

        if response.status_code == 200:
            return response.json()

        if response.status_code in (
            429, 500, 502, 503, 504
        ):
            time.sleep(2 ** (attempt + 1))
            continue

        raise RuntimeError(
            f"FRED HTTP {response.status_code}: "
            f"{endpoint}"
        )

    raise RuntimeError("FRED retries exhausted")


def normalize(payload):

    observations = payload["observations"]

    assert len(observations) == int(payload["count"])

    return {
        r["date"]: Decimal(r["value"]) / 1000
        for r in observations
        if r["value"] != "."
    }


def vintage(client, sid, cutoff, anchor):

    path = CACHE / f"{sid}_{cutoff}_{anchor}.json"

    if path.exists():
        item = json.loads(path.read_bytes())

        assert item["series_id"] == sid
        assert item["vintage_date"] == cutoff
        assert item["observation_date"] == anchor

        return item["payload"]

    payload = fetch(
        client,
        "series/observations",
        series_id=sid,
        realtime_start=cutoff,
        realtime_end=cutoff,
        observation_start=anchor,
        observation_end=anchor,
    )

    item = {
        "series_id": sid,
        "vintage_date": cutoff,
        "observation_date": anchor,
        "retrieved_at": datetime.now(
            timezone.utc
        ).isoformat(),
        "payload": payload,
    }

    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(item, sort_keys=True))
    tmp.replace(path)

    return payload


evidence = {
    "retrieved_at": datetime.now(
        timezone.utc
    ).isoformat(),
    "latest": {},
    "vintages": {},
}

latest = {}
rows = []

with httpx.Client(timeout=60) as client:

    print("=== FACILITY SOURCE METADATA ===")

    for label, sid in SERIES.items():

        metadata = fetch(
            client, "series", series_id=sid
        )

        info = metadata["seriess"][0]

        assert info["units"].startswith("Millions")

        print(
            label, sid, info["title"],
            info["units"], info["frequency"],
        )

        payload = fetch(
            client,
            "series/observations",
            series_id=sid,
            limit=100000,
        )

        latest[label] = normalize(payload)

        evidence["latest"][label] = {
            "metadata": metadata,
            "payload": payload,
        }

        nonzero = {
            d: v for d, v in latest[label].items()
            if v != 0
        }

        print("Numeric observations:", len(latest[label]))

        if nonzero:

            print("First nonzero:", min(nonzero))
            print("Last nonzero:", max(nonzero))
            print("Peak billions:", max(nonzero.values()))

    print("\n=== HISTORICAL FACILITY RECONSTRUCTION ===")

    for i, (_, r) in enumerate(x.iterrows(), start=1):

        anchor = r["primary_date"]
        cutoff = r["vintage_date"]

        result = {
            "evaluation_date": r["evaluation_date"],
            "vintage_date": cutoff,
            "primary_date": anchor,
            "deposit_date": r["deposit_date"],
            "primary_credit_bn": r["primary_credit_bn"],
            "existing_score": r["bank_funding_score"],
            "existing_severity": r["severity"],
        }

        values = {}
        evidence["vintages"][cutoff] = {}

        for label, sid in SERIES.items():

            payload = vintage(
                client, sid, cutoff, anchor
            )

            evidence["vintages"][cutoff][label] = payload

            numeric = normalize(payload)

            value = numeric.get(anchor)

            values[label] = value

            result[f"{label}_bn"] = (
                float(value)
                if value is not None else None
            )

            current = latest[label].get(anchor)

            result[f"{label}_latest_bn"] = (
                float(current)
                if current is not None else None
            )

            result[f"{label}_vintage_difference_bn"] = (
                float(current - value)
                if current is not None
                and value is not None
                else None
            )

        primary = float(r["primary_credit_bn"])

        deposits = (
            r["small_deposits_bn"]
            + r["large_deposits_bn"]
        )

        s4 = r["small_4w_pct"]
        relative = r["relative_4w_pp"]

        # These are illustrative applications of
        # the existing scoring anchors, not new models.

        if values["btfp"] is not None:

            broad = primary + float(values["btfp"])

            result["primary_plus_btfp_bn"] = broad

            result["B_score_illustrative"] = (
                score_bank_funding(
                    100 * broad / deposits,
                    s4,
                    relative,
                )
            )

        if all(v is not None for v in values.values()):

            total = primary + sum(
                float(v) for v in values.values()
            )

            result["three_facility_total_bn"] = total

            result["C_score_illustrative"] = (
                score_bank_funding(
                    100 * total / deposits,
                    s4,
                    relative,
                )
            )

        result["research_only"] = True
        result["intraday_vintage_verified"] = False

        rows.append(result)

        if i % 10 == 0 or i == len(x):
            print(f"Completed {i}/{len(x)}", flush=True)

out = pd.DataFrame(rows)

print("\n=== COVERAGE ===")

print("Assessments:", len(out))

for label in SERIES:

    print(
        label,
        "numeric vintages=", out[f"{label}_bn"].notna().sum(),
        "latest-history differences=",
        (
            out[f"{label}_vintage_difference_bn"]
            .dropna().abs() > 0
        ).sum(),
    )

columns = [
    "evaluation_date",
    "primary_date",
    "primary_credit_bn",
    "btfp_bn",
    "other_credit_bn",
    "primary_plus_btfp_bn",
    "three_facility_total_bn",
    "existing_score",
    "B_score_illustrative",
    "C_score_illustrative",
]

print("\n=== MARCH-JUNE 2023 ===")

print(out.loc[
    out["evaluation_date"].between(
        "2023-03-17", "2023-06-30"
    ),
    columns,
].round(3).to_string(index=False))

print("\n=== RECOVERY: SELECTED MONTH-END ASSESSMENTS ===")

month = out["evaluation_date"].str[:7]

print(out.groupby(month).tail(1)[
    columns
].round(3).to_string(index=False))

print("\n=== ORIGINAL H.4.1 RELEASE CROSS-CHECK ===")

# Wednesday-level balances in billions, directly
# transcribed from the original H.4.1 releases.

official = {
    "2023-03-15": (152.853, 11.943, 142.800),
    "2023-05-03": (5.345, 75.778, 228.217),
}

for anchor, expected in official.items():

    sample = out.loc[out["primary_date"] == anchor]

    if sample.empty:
        print(anchor, "not represented")
        continue

    for _, r in sample.iterrows():

        actual = (
            r["primary_credit_bn"],
            r["btfp_bn"],
            r["other_credit_bn"],
        )

        print(
            anchor,
            "actual=", actual,
            "expected=", expected,
            "match=", all(
                abs(a-b) < .000001
                for a, b in zip(actual, expected)
            ),
        )

report = Path(
    "reports/bank_funding_facility_research.csv"
)

out.to_csv(report, index=False)

stamp = datetime.now(timezone.utc).strftime(
    "%Y%m%dT%H%M%SZ"
)

raw = Path(
    f"data/bank_funding_facilities_{stamp}.json"
)

raw.write_text(json.dumps(
    evidence, sort_keys=True
))

for path in (report, raw):

    print("\nFile:", path)
    print("SHA256:", hashlib.sha256(
        path.read_bytes()
    ).hexdigest())

print("Database writes: NONE")
print("Production changes: NONE")
