"""Global Dollar Funding historical baseline and source audit.

Read-only database access.
No scoring changes or production writes.
"""

import os
import json
import time
import hashlib
import sqlite3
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

db = Path("data/liquidity.db").resolve()

conn = sqlite3.connect(
    db.as_uri() + "?mode=ro", uri=True
)

conn.execute("PRAGMA query_only = ON")

ids = dict(conn.execute("""
    SELECT symbol, id
    FROM indicators
    WHERE category = 'global_dollar_funding'
"""))

assert set(SERIES) <= set(ids)


def load_local(symbol, vintage=None):

    if vintage is None:

        rows = conn.execute("""
            SELECT observation_date, value
            FROM observations
            WHERE indicator_id = ?
            ORDER BY observation_date
        """, (ids[symbol],))

    else:

        rows = conn.execute("""
            SELECT observation_date, value
            FROM observation_vintages
            WHERE indicator_id = ?
              AND vintage_date = ?
            ORDER BY observation_date
        """, (ids[symbol], vintage))

    return {
        d: Decimal(str(v))
        for d, v in rows
        if v is not None
    }


latest = {
    symbol: load_local(symbol)
    for symbol in SERIES
}

print("=== LOCAL SERIES COVERAGE ===")

for symbol, values in latest.items():

    days = sorted(values)

    print("\nSeries:", symbol)
    print("Observations:", len(days))
    print("First:", days[0], values[days[0]])
    print("Last:", days[-1], values[days[-1]])

    print("Weekdays:", dict(Counter(
        date.fromisoformat(d).strftime("%A")
        for d in days
    )))

    print("Observation intervals:", dict(Counter(
        (
            date.fromisoformat(b)
            - date.fromisoformat(a)
        ).days
        for a, b in zip(days, days[1:])
    )))

    nonzero = {
        d: v for d, v in values.items()
        if v != 0
    }

    print("Nonzero observations:", len(nonzero))

    if nonzero:

        print("First nonzero:", min(nonzero))
        print("Last nonzero:", max(nonzero))

        peak = max(nonzero, key=nonzero.get)

        print("Peak:", peak, nonzero[peak])

    print("Vintage coverage:", conn.execute("""
        SELECT COUNT(*),
               COUNT(DISTINCT vintage_date),
               MIN(vintage_date),
               MAX(vintage_date)
        FROM observation_vintages
        WHERE indicator_id = ?
    """, (ids[symbol],)).fetchone())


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

    rows = payload["observations"]

    assert len(rows) == int(payload["count"])

    result = {}

    for r in rows:

        if r["value"] == ".":
            continue

        d = r["date"]
        value = Decimal(r["value"]) / 1000

        assert d not in result
        assert value.is_finite()
        assert value >= 0

        result[d] = value

    return result


def severity(swaps, fima):

    if swaps >= 250:
        return "Critical"

    if swaps >= 50:
        return "Warning"

    if swaps >= 10 or fima >= 5:
        return "Watch"

    return "Normal"


def calculate(data, assessment, strict_cutoff):

    cutoff = assessment - timedelta(days=1)

    swap_limit = str(
        cutoff if strict_cutoff else assessment
    )

    swaps = {
        d: v for d, v in data[SWAPS].items()
        if d <= swap_limit
    }

    if not swaps:
        raise RuntimeError("Missing swap observations")

    swap_dates = sorted(swaps)
    sd = swap_dates[-1]
    sv = swaps[sd]

    swap_window = swap_dates[-4:]

    fd = None
    fv = Decimal("0")
    fima_window = []
    fima_max = Decimal("0")

    if assessment >= FIMA_START:

        fima = {
            d: v for d, v in data[FIMA].items()
            if str(FIMA_START) <= d <= str(cutoff)
        }

        if not fima:
            raise RuntimeError(
                "Missing operational-period FIMA data"
            )

        fima_dates = sorted(fima)
        fd = fima_dates[-1]
        fv = fima[fd]

        fima_window = fima_dates[-4:]

        fima_max = max(
            fima[d] for d in fima_window
        )

    score = score_global_dollar_funding(
        float(sv), float(fv)
    )

    swap_only = score_global_dollar_funding(
        float(sv), 0.0
    )

    source_dates = {"swaps": sd}

    if fd is not None:
        source_dates["fima"] = fd

    return {
        "swap_date": sd,
        "fima_date": fd,

        "oldest_source_date":
            min(source_dates.values()),

        "source_dates": source_dates,

        "swap_bn": float(sv),
        "fima_bn": float(fv),

        "swap_4w_max_bn": float(max(
            swaps[d] for d in swap_window
        )),

        "fima_4w_max_bn": float(fima_max),

        "swap_window_dates": swap_window,
        "fima_window_dates": fima_window,

        "swap_age_days": (
            assessment - date.fromisoformat(sd)
        ).days,

        "fima_age_days": (
            assessment - date.fromisoformat(fd)
        ).days if fd else None,

        "swap_only_score": swap_only,

        "fima_increment_after_cap":
            score - swap_only,

        "score": score,

        "severity": severity(
            float(sv), float(fv)
        ),
    }


baseline = pd.read_csv(
    "reports/pressure_monthly_calibration.csv"
)

assert len(baseline) == 95

print("\nBaseline columns:")

print([
    c for c in baseline.columns
    if "global_dollar" in c
])

evidence = {
    "retrieved_at": datetime.now(
        timezone.utc
    ).isoformat(),
    "latest": {},
    "vintages": {},
}

source_rows = []
monthly_rows = []

with httpx.Client(timeout=60) as client:

    print("\n=== LATEST SOURCE RECONCILIATION ===")

    for symbol, sid in SERIES.items():

        metadata = fetch(
            client, "series", series_id=sid
        )

        info = metadata["seriess"][0]

        print("\n", symbol)
        print("Title:", info["title"])
        print("Frequency:", info["frequency"])
        print("Units:", info["units"])
        print("Adjustment:", info["seasonal_adjustment"])

        assert info["units"].startswith("Millions")

        payload = fetch(
            client,
            "series/observations",
            series_id=sid,
            limit=100000,
        )

        remote = normalize(payload)
        local = latest[symbol]

        evidence["latest"][symbol] = {
            "metadata": metadata,
            "payload": payload,
            "local_values": local,
        }

        counts = Counter()

        for d in sorted(set(local) | set(remote)):

            a = local.get(d)
            b = remote.get(d)

            if b is None:
                status = "source_missing"

            elif a is None:

                if d < min(local):
                    status = "source_older_than_local"

                elif d > max(local):
                    status = "source_newer_than_local"

                else:
                    status = "recoverable_local_missing"

            elif a == b:
                status = "exact_match"

            else:
                status = "value_difference"

            counts[status] += 1

            source_rows.append({
                "symbol": symbol,
                "observation_date": d,
                "local_billions": a,
                "source_billions": b,
                "difference_billions": (
                    b-a
                    if a is not None and b is not None
                    else None
                ),
                "status": status,
            })

        print("Comparison:", dict(counts))


    print("\n=== MONTHLY HISTORICAL RECONSTRUCTION ===")

    for i, (_, row) in enumerate(
        baseline.iterrows(), start=1
    ):

        assessment = date.fromisoformat(
            row["evaluation_date"]
        )

        cutoff = str(
            assessment - timedelta(days=1)
        )

        start = str(
            assessment - timedelta(days=70)
        )

        active = [SWAPS]

        if assessment >= FIMA_START:
            active.append(FIMA)

        local = {}
        archived = {}

        evidence["vintages"][cutoff] = {}

        result = {
            "evaluation_date": str(assessment),
            "vintage_date": cutoff,

            "A_score":
                row["global_dollar_funding_score"],

            "A_anchor": row.get(
                "global_dollar_funding_observation_date"
            ),

            "A_source_dates": row.get(
                "global_dollar_funding_source_dates"
            ),

            "fima_applicable":
                assessment >= FIMA_START,

            "research_only": True,

            "intraday_publication_verified": False,
        }

        for symbol in active:

            local[symbol] = load_local(
                symbol, cutoff
            )

            payload = fetch(
                client,
                "series/observations",
                series_id=SERIES[symbol],
                realtime_start=cutoff,
                realtime_end=cutoff,
                observation_start=start,
                observation_end=cutoff,
                limit=100000,
            )

            archived[symbol] = normalize(payload)

            assert all(
                d <= cutoff
                for d in archived[symbol]
            )

            evidence["vintages"][cutoff][symbol] = {
                "payload": payload,
                "local_values": local[symbol],
            }

            local_dates = sorted(
                d for d in local[symbol]
                if d <= cutoff
            )[-4:]

            remote_dates = sorted(
                archived[symbol]
            )[-4:]

            common = (
                set(local_dates)
                & set(remote_dates)
            )

            result[f"{symbol}_window_match"] = (
                bool(remote_dates)
                and local_dates == remote_dates
            )

            result[f"{symbol}_values_compared"] = (
                len(common)
            )

            result[f"{symbol}_value_differences"] = sum(
                local[symbol][d]
                != archived[symbol][d]
                for d in common
            )

            result[f"{symbol}_future_local_dates"] = sum(
                d > cutoff
                for d in local[symbol]
            )

        for model, data, strict in [
            ("B", local, False),
            ("C", archived, True),
        ]:

            try:

                values = calculate(
                    data, assessment, strict
                )

                result.update({
                    f"{model}_{k}": (
                        json.dumps(v)
                        if isinstance(v, (dict, list))
                        else v
                    )
                    for k, v in values.items()
                })

                result[f"{model}_status"] = "calculated"

            except RuntimeError as exc:

                result[f"{model}_status"] = (
                    "unavailable"
                )

                result[f"{model}_error"] = str(exc)

        if result["B_status"] == "calculated":

            result["B_minus_A"] = (
                result["B_score"] - result["A_score"]
            )

            result["B_anchor_match"] = (
                result["B_oldest_source_date"]
                == result["A_anchor"]
            )

        if result["C_status"] == "calculated":

            result["C_minus_A"] = (
                result["C_score"] - result["A_score"]
            )

            result["C_composite_effect"] = (
                .07 * result["C_minus_A"]
            )

        if (
            result["B_status"] == "calculated"
            and result["C_status"] == "calculated"
        ):

            result["C_minus_B"] = (
                result["C_score"] - result["B_score"]
            )

        monthly_rows.append(result)

        if i % 10 == 0 or i == len(baseline):

            print(
                f"Completed {i}/{len(baseline)}",
                flush=True,
            )

conn.close()

x = pd.DataFrame(monthly_rows)

print("\n=== BASELINE COVERAGE ===")

for model in ("B", "C"):

    print(model, x[f"{model}_status"].value_counts())

print("Original anchor matches:",
      x["B_anchor_match"].sum())

print("\n=== SCORE RECONCILIATION ===")

for field in [
    "B_minus_A",
    "C_minus_B",
    "C_minus_A",
]:

    values = x[field].dropna()

    print(
        field,
        "comparisons=", len(values),
        "exact=", (values.abs() <= .000001).sum(),
        "mean_abs=", values.abs().mean(),
        "max_abs=", values.abs().max(),
    )

print("\n=== HISTORICAL VINTAGE RECONCILIATION ===")

for symbol in SERIES:

    print(
        symbol,
        "matching windows=",
        x[f"{symbol}_window_match"].sum(),

        "comparisons=",
        x[f"{symbol}_values_compared"].sum(),

        "differences=",
        x[f"{symbol}_value_differences"].sum(),

        "future local dates=",
        x[f"{symbol}_future_local_dates"].sum(),
    )

print("\n=== RECONCILIATION EXCEPTIONS ===")

exceptions = x.loc[
    (x["B_status"] != "calculated")
    | (x["C_status"] != "calculated")
    | (x["B_minus_A"].abs() > .000001)
    | (x["C_minus_B"].abs() > .000001)
    | (x["B_anchor_match"] == False)
]

print(exceptions.to_string(index=False))

valid = x.loc[
    x["C_status"] == "calculated"
]

print("\n=== SCORE DISTRIBUTION ===")

for field in [
    "C_score",
    "C_swap_only_score",
    "C_fima_increment_after_cap",
]:

    values = valid[field]

    print(
        field,
        "mean=", values.mean(),
        "std=", values.std(ddof=0),
        "max=", values.max(),
        "positive=", (values > 0).sum(),
    )

print("\nSeverity:")
print(valid["C_severity"].value_counts())

print("\nSwap observation ages:")
print(valid["C_swap_age_days"].value_counts().sort_index())

print("\nFIMA observation ages:")
print(valid["C_fima_age_days"].value_counts().sort_index())

columns = [
    "evaluation_date",
    "C_swap_date",
    "C_fima_date",
    "C_swap_bn",
    "C_fima_bn",
    "C_swap_only_score",
    "C_fima_increment_after_cap",
    "C_score",
    "C_severity",
]

print("\n=== HIGHEST HISTORICAL SCORES ===")

print(valid.nlargest(20, "C_score")[
    columns
].round(4).to_string(index=False))

print("\n=== HIGHEST FIMA UTILIZATION ===")

print(valid.nlargest(15, "C_fima_bn")[
    columns
].round(4).to_string(index=False))

print("\n=== FIMA LAUNCH PERIOD ===")

print(valid.loc[
    valid["evaluation_date"].between(
        "2020-01-01", "2020-08-31"
    ),
    columns,
].round(4).to_string(index=False))

print("\n=== FIMA WATCH WITHOUT SWAP WATCH ===")

print(valid.loc[
    (valid["C_swap_bn"] < 10)
    & (valid["C_fima_bn"] >= 5),
    columns,
].round(4).to_string(index=False))

source_path = Path(
    "reports/global_dollar_funding_source_audit.csv"
)

monthly_path = Path(
    "reports/global_dollar_funding_monthly_audit.csv"
)

pd.DataFrame(source_rows).to_csv(
    source_path, index=False
)

x.to_csv(monthly_path, index=False)

stamp = datetime.now(timezone.utc).strftime(
    "%Y%m%dT%H%M%SZ"
)

raw = Path(
    f"data/global_dollar_funding_evidence_{stamp}.json"
)

raw.write_text(json.dumps(
    evidence,
    default=str,
    sort_keys=True,
))

for path in (source_path, monthly_path, raw):

    print("\nFile:", path)

    print("SHA256:", hashlib.sha256(
        path.read_bytes()
    ).hexdigest())

print("Database writes: NONE")
print("Production changes: NONE")
