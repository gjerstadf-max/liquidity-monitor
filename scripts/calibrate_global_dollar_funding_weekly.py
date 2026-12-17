"""Weekly point-in-time Global Dollar Funding research."""

import os
import json
import time
import hashlib
import httpx
import pandas as pd

from pathlib import Path
from decimal import Decimal
from datetime import date, datetime, timedelta, timezone
from collections import Counter
from dotenv import dotenv_values

from backend.scoring.factors import (
    score_global_dollar_funding,
)

SWAPS = "central_bank_liquidity_swaps"
FIMA = "fima_repo"

SERIES = {
    SWAPS: "SWPT",
    FIMA: "H41RESPPALGTRFNWW",
}

FIMA_START = date(2020, 4, 6)

EVIDENCE = Path(
    "data/global_dollar_funding_evidence_20261217T212948Z.json"
)

assert hashlib.sha256(EVIDENCE.read_bytes()).hexdigest() == (
    "b21b3373590831371c1f8be30b68e4ee"
    "ed3df103fdc588b03078e71a78874074"
)

evidence = json.loads(EVIDENCE.read_bytes())

BANK = Path(
    "reports/bank_funding_weekly_pit_research.csv"
)

assert hashlib.sha256(BANK.read_bytes()).hexdigest() == (
    "fcd3b220ca2c26f78157d743e7a2b2712"
    "10febb9f372d9813323bac302d4db61"
)

weekly = pd.read_csv(BANK).sort_values(
    "evaluation_date"
)

assert len(weekly) == 410
assert weekly["evaluation_date"].is_unique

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

CACHE = Path("data/global_dollar_funding_weekly_vintages")
CACHE.mkdir(parents=True, exist_ok=True)

counts = Counter()


def normalize(payload, cutoff=None):

    rows = payload["observations"]

    assert len(rows) == int(payload["count"])

    values = {}

    for r in rows:

        if r["value"] == ".":
            continue

        d = date.fromisoformat(r["date"])

        if cutoff is not None:
            assert d <= cutoff

        assert d.weekday() == 2
        assert d not in values

        value = Decimal(r["value"]) / 1000

        assert value.is_finite()
        assert value >= 0

        values[d] = value

    return values


latest = {
    symbol: normalize(
        evidence["latest"][symbol]["payload"]
    )
    for symbol in SERIES
}


def retrieve(client, symbol, cutoff, start):

    existing = evidence["vintages"].get(
        str(cutoff), {}
    ).get(symbol)

    if existing is not None:

        counts["monthly_evidence"] += 1
        return existing["payload"]

    path = CACHE / f"{symbol}_{cutoff}.json"

    if path.exists():

        saved = json.loads(path.read_bytes())

        assert saved["series_id"] == SERIES[symbol]
        assert saved["vintage_date"] == str(cutoff)
        assert saved["observation_start"] == str(start)

        counts["cached"] += 1

        return saved["payload"]

    for attempt in range(5):

        time.sleep(.65)

        try:

            response = client.get(
                "https://api.stlouisfed.org/fred/series/observations",
                params={
                    "api_key": key,
                    "file_type": "json",
                    "series_id": SERIES[symbol],
                    "realtime_start": str(cutoff),
                    "realtime_end": str(cutoff),
                    "observation_start": str(start),
                    "observation_end": str(cutoff),
                    "limit": 100000,
                },
            )

        except httpx.RequestError:

            if attempt == 4:
                raise RuntimeError(
                    f"Network failure: {symbol} {cutoff}"
                ) from None

            time.sleep(2 ** attempt)
            continue

        if response.status_code == 200:

            payload = response.json()

            normalize(payload, cutoff)

            saved = {
                "series_id": SERIES[symbol],
                "vintage_date": str(cutoff),
                "observation_start": str(start),
                "retrieved_at": datetime.now(
                    timezone.utc
                ).isoformat(),
                "payload": payload,
            }

            tmp = path.with_suffix(".tmp")

            tmp.write_text(
                json.dumps(saved, sort_keys=True)
            )

            tmp.replace(path)

            counts["downloaded"] += 1

            return payload

        if response.status_code in (
            429, 500, 502, 503, 504
        ):
            time.sleep(2 ** (attempt + 1))
            continue

        raise RuntimeError(
            f"FRED HTTP {response.status_code}: "
            f"{symbol} {cutoff}"
        )

    raise RuntimeError(
        f"Retries exhausted: {symbol} {cutoff}"
    )


def change(series, anchor, weeks):

    previous = anchor - timedelta(weeks=weeks)

    if previous not in series:
        return None

    return float(
        series[anchor] - series[previous]
    )


def severity(swaps, fima):

    if swaps >= 250:
        return "Critical"

    if swaps >= 50:
        return "Warning"

    if swaps >= 10 or fima >= 5:
        return "Watch"

    return "Normal"


def diagnostics(series, anchor, symbol):

    dates = sorted(series)[-4:]

    common = [
        d for d in dates
        if d in latest[symbol]
    ]

    return {
        "change_1w_bn": change(series, anchor, 1),
        "change_4w_bn": change(series, anchor, 4),

        "4w_max_bn": float(max(
            series[d] for d in dates
        )),

        "window_observations": len(dates),

        "window_contiguous": (
            len(dates) == 4
            and (dates[-1] - dates[0]).days == 21
        ),

        "latest_values_compared": len(common),

        "latest_value_differences": sum(
            series[d] != latest[symbol][d]
            for d in common
        ),

        "latest_anchor_difference_bn": (
            float(
                latest[symbol][anchor]
                - series[anchor]
            )
            if anchor in latest[symbol]
            else None
        ),
    }


results = []

print("=== WEEKLY ASSESSMENT SCHEDULE ===")
print("Assessments:", len(weekly))
print("First:", weekly["evaluation_date"].min())
print("Last:", weekly["evaluation_date"].max())

with httpx.Client(timeout=60) as client:

    for i, (_, base) in enumerate(
        weekly.iterrows(), start=1
    ):

        assessment = date.fromisoformat(
            base["evaluation_date"]
        )

        cutoff = assessment - timedelta(days=1)
        start = assessment - timedelta(days=70)

        applicable = assessment >= FIMA_START

        active = [SWAPS]

        if applicable:
            active.append(FIMA)

        data = {}

        for symbol in active:

            payload = retrieve(
                client, symbol, cutoff, start
            )

            data[symbol] = normalize(
                payload, cutoff
            )

        swaps = data[SWAPS]

        fima = {
            d: v for d, v in data.get(FIMA, {}).items()
            if d >= FIMA_START
        }

        row = {
            "evaluation_date": str(assessment),
            "vintage_date": str(cutoff),

            "funding_score": base["funding_score"],
            "repo_score": base["repo_score"],
            "bank_funding_score":
                base["bank_funding_score"],

            "fima_applicable": applicable,

            "status": "unavailable",

            "intraday_publication_verified": False,
            "research_only": True,
        }

        if not swaps:

            row["error"] = "Missing swaps"

        elif applicable and not fima:

            row["error"] = (
                "Missing operational-period FIMA"
            )

        else:

            sd = max(swaps)
            sv = float(swaps[sd])

            fd = max(fima) if applicable else None

            # Structural zero scoring contribution only
            # before the facility became operational.
            fv = float(fima[fd]) if applicable else 0.0

            score = score_global_dollar_funding(sv, fv)

            swap_only = score_global_dollar_funding(
                sv, 0.0
            )

            row.update({
                "status": "calculated",

                "swap_date": str(sd),
                "fima_date": str(fd) if fd else None,

                "oldest_source_date": str(
                    min(sd, fd) if fd else sd
                ),

                "swap_age_days": (assessment-sd).days,

                "fima_age_days": (
                    (assessment-fd).days
                    if fd else None
                ),

                "swap_bn": sv,
                "fima_bn": fv,

                "swap_only_score": swap_only,
                "fima_increment_after_cap":
                    score-swap_only,

                "global_dollar_score": score,

                "severity": severity(sv, fv),

                "composite_contribution":
                    .07 * score,
            })

            for prefix, series, anchor, symbol in [
                ("swap", swaps, sd, SWAPS),
                ("fima", fima, fd, FIMA),
            ]:

                if anchor is not None:

                    values = diagnostics(
                        series, anchor, symbol
                    )

                    row.update({
                        f"{prefix}_{k}": v
                        for k, v in values.items()
                    })

        results.append(row)

        if i % 10 == 0 or i == len(weekly):

            print(
                f"Completed {i}/{len(weekly)}",
                dict(counts),
                flush=True,
            )


x = pd.DataFrame(results)

print("\n=== RECONSTRUCTION COVERAGE ===")

print(x["status"].value_counts())
print("Source requests:", dict(counts))

print("\nUnavailable assessments:")

print(x.loc[
    x["status"] != "calculated"
].to_string(index=False))

valid = x.loc[
    x["status"] == "calculated"
].copy()

print("\n=== LATEST HISTORY VERSUS VINTAGES ===")

for prefix in ["swap", "fima"]:

    print(
        prefix,
        "comparisons=",
        valid[f"{prefix}_latest_values_compared"].sum(),
        "differences=",
        valid[f"{prefix}_latest_value_differences"].sum(),
    )

print("\n=== MONTHLY CROSS-CHECK ===")

monthly = pd.read_csv(
    "reports/global_dollar_funding_monthly_audit.csv"
)

assert len(monthly) == 95

matched = valid.merge(
    monthly[[
        "evaluation_date",
        "C_score",
        "C_swap_date",
        "C_fima_date",
    ]],
    on="evaluation_date",
    validate="one_to_one",
)

difference = (
    matched["global_dollar_score"]
    - matched["C_score"]
).abs()

print("Matched assessments:", len(matched))
print("Maximum score difference:", difference.max())

assert len(matched) > 0
assert difference.max() <= .000001

assert (
    matched["swap_date"]
    == matched["C_swap_date"]
).all()

assert (
    matched["fima_date"].fillna("")
    == matched["C_fima_date"].fillna("")
).all()

print("\n=== SCORE DISTRIBUTION ===")

for field in [
    "global_dollar_score",
    "swap_only_score",
    "fima_increment_after_cap",
]:

    v = valid[field]

    print(
        field,
        "mean=", v.mean(),
        "std=", v.std(ddof=0),
        "max=", v.max(),
        "positive=", (v > 0).sum(),
        ">=50=", (v >= 50).sum(),
    )

print("\nSeverity:")
print(valid["severity"].value_counts())

for prefix in ["swap", "fima"]:

    print(f"\n{prefix} observation ages:")

    print(
        valid[f"{prefix}_age_days"]
        .value_counts().sort_index()
    )

    print(
        "Incomplete four-observation windows:",
        (
            valid[f"{prefix}_window_contiguous"]
            == False
        ).sum(),
    )

columns = [
    "evaluation_date",
    "swap_date",
    "fima_date",
    "swap_bn",
    "fima_bn",
    "swap_change_1w_bn",
    "swap_change_4w_bn",
    "global_dollar_score",
    "bank_funding_score",
    "funding_score",
    "repo_score",
    "severity",
]

print("\n=== HIGHEST WEEKLY SCORES ===")

print(
    valid.nlargest(20, "global_dollar_score")[columns]
    .round(4).to_string(index=False)
)

print("\n=== FIMA WATCH WITHOUT SWAP WATCH ===")

print(valid.loc[
    (valid["swap_bn"] < 10)
    & (valid["fima_bn"] >= 5),
    columns,
].round(4).to_string(index=False))

print("\n=== MARCH-JUNE 2020 ===")

print(valid.loc[
    valid["evaluation_date"].between(
        "2020-03-01", "2020-06-30"
    ),
    columns,
].round(4).to_string(index=False))

print("\n=== FEBRUARY-MAY 2023 ===")

print(valid.loc[
    valid["evaluation_date"].between(
        "2023-02-01", "2023-05-31"
    ),
    columns,
].round(4).to_string(index=False))

print("\n=== CROSS-FACTOR CORRELATIONS ===")

corr_columns = [
    "global_dollar_score",
    "swap_only_score",
    "fima_increment_after_cap",
    "bank_funding_score",
    "funding_score",
    "repo_score",
]

for method in ["pearson", "spearman"]:

    print(method)

    print(
        valid[corr_columns].corr(method=method)
        .round(4).to_string()
    )

out = Path(
    "reports/global_dollar_funding_weekly_pit_research.csv"
)

x.to_csv(out, index=False)

print("\nReport:", out)

print("SHA256:", hashlib.sha256(
    out.read_bytes()
).hexdigest())

print("Database writes: NONE")
print("Production changes: NONE")
