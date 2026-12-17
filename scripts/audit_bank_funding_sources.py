"""Independent Bank Funding source and vintage audit."""

import csv
import json
import os
import time
import hashlib
import sqlite3
import httpx

from pathlib import Path
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from collections import Counter

from dotenv import dotenv_values

from backend.scoring.factors import score_bank_funding

PRIMARY = "fed_primary_credit"
SMALL = "bank_deposits_small"
LARGE = "bank_deposits_large"
TIME = "bank_large_time_deposits_small"

SERIES = {
    PRIMARY: "WLCFLPCL",
    SMALL: "DPSSCBW027SBOG",
    LARGE: "DPSLCBW027SBOG",
    TIME: "LTDSCBW027SBOG",
}

BASELINE = Path(
    "reports/bank_funding_monthly_baseline.csv"
)

assert hashlib.sha256(BASELINE.read_bytes()).hexdigest() == (
    "796bbed34cc3c633384155e09e0cb1db"
    "3b15b53741ad7b1e03fb50ea5549976f"
)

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
    WHERE category = 'bank_funding'
"""))

assert set(SERIES) <= set(ids)


def fetch(client, endpoint, **params):

    for attempt in range(4):

        time.sleep(0.65)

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

            if attempt == 3:
                raise RuntimeError(
                    "FRED network request failed"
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


def normalize(symbol, payload):

    rows = payload["observations"]

    assert len(rows) == int(payload["count"])

    result = {}

    for row in rows:

        if row["value"] == ".":
            continue

        d = row["date"]
        value = Decimal(row["value"])

        if symbol == PRIMARY:
            value /= Decimal("1000")

        assert value.is_finite()
        assert d not in result

        result[d] = value

    return result


def local_history(symbol, vintage=None):

    if vintage is None:

        rows = conn.execute("""
            SELECT observation_date, value
            FROM observations
            WHERE indicator_id = ?
              AND value IS NOT NULL
            ORDER BY observation_date
        """, (ids[symbol],))

    else:

        rows = conn.execute("""
            SELECT observation_date, value
            FROM observation_vintages
            WHERE indicator_id = ?
              AND vintage_date = ?
              AND observation_date <= ?
              AND value IS NOT NULL
            ORDER BY observation_date
        """, (
            ids[symbol], vintage, vintage,
        ))

    return {
        d: Decimal(str(v))
        for d, v in rows
    }


def window(series, n=14):

    return sorted(series)[-n:]


def change(series, anchor, weeks):

    previous = str(
        date.fromisoformat(anchor)
        - timedelta(weeks=weeks)
    )

    if previous not in series:
        raise RuntimeError(
            f"Missing exact weekly lag: {previous}"
        )

    assert series[previous] > 0

    return float(
        (series[anchor] / series[previous] - 1) * 100
    )


def severity(primary, small, migration):

    confirmation = small <= -1 or migration <= -2.5

    if primary >= 0.75:
        return "Critical"

    if primary >= 0.50 or (
        primary >= 0.25 and confirmation
    ):
        return "Warning"

    if primary >= 0.10 or (
        small <= -2 and migration <= -1.5
    ):
        return "Watch"

    return "Normal"


def save_csv(path, rows):

    fields = list(dict.fromkeys(
        k for r in rows for k in r
    ))

    with open(path, "w", newline="") as f:

        writer = csv.DictWriter(
            f, fieldnames=fields
        )

        writer.writeheader()
        writer.writerows(rows)

    print("Report:", path)

    print("SHA256:", hashlib.sha256(
        Path(path).read_bytes()
    ).hexdigest())


with BASELINE.open(newline="") as f:
    baseline = list(csv.DictReader(f))

assert len(baseline) == 95

latest = {
    symbol: local_history(symbol)
    for symbol in SERIES
}

evidence = {
    "retrieved_at": datetime.now(
        timezone.utc
    ).isoformat(),
    "latest": {},
    "vintages": {},
}

source_audit = []
monthly = []

with httpx.Client(timeout=60) as client:

    print("=== LATEST SOURCE RECONCILIATION ===")

    for symbol, sid in SERIES.items():

        metadata = fetch(
            client, "series", series_id=sid
        )

        info = metadata["seriess"][0]

        units = info["units"]

        print("\nSeries:", symbol)
        print("FRED ID:", sid)
        print("Units:", units)
        print("Frequency:", info["frequency"])
        print("Seasonal adjustment:",
              info["seasonal_adjustment"])

        expected_units = (
            "Millions" if symbol == PRIMARY
            else "Billions"
        )

        assert units.startswith(expected_units), (
            f"Unexpected units: {symbol}: {units}"
        )

        payload = fetch(
            client,
            "series/observations",
            series_id=sid,
            limit=100000,
        )

        source = normalize(symbol, payload)
        local = latest[symbol]

        evidence["latest"][symbol] = {
            "metadata": metadata,
            "payload": payload,
            "local_values": local,
        }

        counts = Counter()

        first, last = min(local), max(local)

        for d in sorted(set(local) | set(source)):

            a = local.get(d)
            b = source.get(d)

            if b is None:
                status = "source_missing"

            elif a is None:

                if d < first:
                    status = "source_older_than_local"
                elif d > last:
                    status = "source_newer_than_local"
                else:
                    status = "recoverable_local_missing"

            elif a == b:
                status = "exact_match"

            else:
                status = "value_difference"

            counts[status] += 1

            source_audit.append({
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

    print("\n=== MONTHLY ALFRED RECONCILIATION ===")

    for i, row in enumerate(baseline, start=1):

        d = date.fromisoformat(
            row["evaluation_date"]
        )

        cutoff = str(d - timedelta(days=1))

        start = str(d - timedelta(days=140))

        source_dates = json.loads(
            row["saved_source_dates"]
        )

        original_primary_date = source_dates[
            "primary_credit"
        ]

        original_deposit_date = source_dates[
            "deposits"
        ]

        denominator = (
            Decimal(row["small_deposits_billions"])
            + Decimal(row["large_deposits_billions"])
        )

        original_ratio = float(
            latest[PRIMARY][original_primary_date]
            / denominator * 100
        )

        original_score = score_bank_funding(
            original_ratio,
            float(row["small_deposits_4w_pct"]),
            float(row["small_minus_large_4w_pp"]),
        )

        saved_score = float(row["saved_score"])

        assert abs(
            original_score - saved_score
        ) <= 0.000001

        archived = {}
        stored = {}

        evidence["vintages"][cutoff] = {}

        for symbol, sid in SERIES.items():

            payload = fetch(
                client,
                "series/observations",
                series_id=sid,
                realtime_start=cutoff,
                realtime_end=cutoff,
                observation_start=start,
                observation_end=cutoff,
                limit=100000,
            )

            archived[symbol] = normalize(
                symbol, payload
            )

            assert all(
                day <= cutoff
                for day in archived[symbol]
            )

            if symbol != PRIMARY:

                stored[symbol] = local_history(
                    symbol, cutoff
                )

            evidence["vintages"][cutoff][symbol] = {
                "payload": payload,
                "local_values": (
                    stored.get(symbol)
                ),
            }

        result = {
            "evaluation_date": str(d),
            "vintage_date": cutoff,
            "A_original_score": original_score,
            "B_calendar_corrected_score":
                float(row["score"]),
            "B_minus_A":
                float(row["score"]) - original_score,
            "A_primary_date": original_primary_date,
            "A_deposit_date": original_deposit_date,
            "B_primary_date": row["primary_credit_date"],
            "B_deposit_date": row["deposit_date"],
            "original_anchor_match": (
                min(
                    original_primary_date,
                    original_deposit_date,
                ) == row["saved_anchor"]
            ),
            "status": "unavailable",
            "research_only": True,
            "intraday_vintage_verified": False,
        }

        for symbol in (SMALL, LARGE, TIME):

            remote_window = window(
                archived[symbol]
            )

            local_window = window(
                stored[symbol]
            )

            common = (
                set(remote_window)
                & set(local_window)
            )

            result[f"{symbol}_window_match"] = (
                len(remote_window) == 14
                and remote_window == local_window
            )

            result[f"{symbol}_values_compared"] = (
                len(common)
            )

            result[f"{symbol}_value_differences"] = sum(
                archived[symbol][day]
                != stored[symbol][day]
                for day in common
            )

        p = archived[PRIMARY]
        small = archived[SMALL]
        large = archived[LARGE]
        td = archived[TIME]

        if p:

            primary_date = max(p)

            result["C_primary_date"] = primary_date

            result["primary_anchor_matches_B"] = (
                primary_date == row["primary_credit_date"]
            )

            result["primary_value_difference_billions"] = (
                float(
                    p[primary_date]
                    - latest[PRIMARY][primary_date]
                )
                if primary_date in latest[PRIMARY]
                else None
            )

        if not p or not small or not large:

            monthly.append(result)
            continue

        common_deposit_dates = set(small) & set(large)

        if not common_deposit_dates:

            monthly.append(result)
            continue

        deposit_date = max(common_deposit_dates)

        result["C_deposit_date"] = deposit_date

        result["C_deposit_dates_aligned"] = (
            max(small) == max(large)
        )

        # Require current and exact calendar-week lags.

        required = {
            deposit_date,
            str(
                date.fromisoformat(deposit_date)
                - timedelta(weeks=4)
            ),
            str(
                date.fromisoformat(deposit_date)
                - timedelta(weeks=13)
            ),
        }

        if not required <= common_deposit_dates:

            monthly.append(result)
            continue

        sv = small[deposit_date]
        lv = large[deposit_date]
        pv = p[primary_date]

        assert sv > 0 and lv > 0 and pv >= 0

        ratio = float(
            pv / (sv + lv) * 100
        )

        s4 = change(small, deposit_date, 4)
        l4 = change(large, deposit_date, 4)

        s13 = change(small, deposit_date, 13)
        l13 = change(large, deposit_date, 13)

        migration = s4 - l4

        c = score_bank_funding(
            ratio, s4, migration
        )

        td4 = None

        if td:

            td_anchor = max(td)

            prior = str(
                date.fromisoformat(td_anchor)
                - timedelta(weeks=4)
            )

            if prior in td:
                td4 = change(td, td_anchor, 4)

        result.update({
            "status": "calculated",
            "C_primary_billions": float(pv),
            "C_primary_ratio_pct": ratio,
            "C_small_deposits_billions": float(sv),
            "C_large_deposits_billions": float(lv),
            "C_small_4w_pct": s4,
            "C_large_4w_pct": l4,
            "C_small_13w_pct": s13,
            "C_large_13w_pct": l13,
            "C_relative_4w_pp": migration,
            "C_time_deposits_4w_pct": td4,
            "C_score": c,
            "C_severity": severity(
                ratio, s4, migration
            ),
            "B_severity": row["severity"],
            "C_minus_B":
                c - float(row["score"]),
            "C_minus_A":
                c - original_score,
            "composite_effect":
                0.10 * (c - original_score),
        })

        monthly.append(result)

        if i % 10 == 0 or i == len(baseline):
            print(
                f"Completed {i}/{len(baseline)}",
                flush=True,
            )

conn.close()

print("\n=== ORIGINAL BASELINE VALIDATION ===")

print("Original scores reproduced:", len(monthly))

print("Original overall anchors reproduced:", sum(
    r["original_anchor_match"] for r in monthly
))

print("\n=== DEPOSIT VINTAGE VALIDATION ===")

for symbol in (SMALL, LARGE, TIME):

    print(
        symbol,
        "matching windows=", sum(
            r[f"{symbol}_window_match"]
            for r in monthly
        ),
        "comparisons=", sum(
            r[f"{symbol}_values_compared"]
            for r in monthly
        ),
        "differences=", sum(
            r[f"{symbol}_value_differences"]
            for r in monthly
        ),
    )

print("\n=== PRIMARY CREDIT VINTAGE VALIDATION ===")

print("Matching corrected anchors:", sum(
    r.get("primary_anchor_matches_B", False)
    for r in monthly
))

comparisons = [
    r["primary_value_difference_billions"]
    for r in monthly
    if r.get(
        "primary_value_difference_billions"
    ) is not None
]

print("Comparable values:", len(comparisons))

print("Value differences:", sum(
    v != 0 for v in comparisons
))

print("Maximum revision, billions:", max(
    (abs(v) for v in comparisons),
    default=None,
))

print("\n=== MODEL SENSITIVITY ===")

calculated = [
    r for r in monthly
    if r["status"] == "calculated"
]

print("Model C available:", len(calculated))

for field in ("B_minus_A", "C_minus_B", "C_minus_A"):

    errors = [
        abs(r[field])
        for r in calculated
    ]

    print(
        field,
        "mean_abs=", (
            sum(errors)/len(errors)
            if errors else None
        ),
        "max_abs=", max(errors, default=None),
        "changes=", sum(
            e > 0.000001 for e in errors
        ),
    )

print("\n=== VINTAGE AND PUBLICATION EXCEPTIONS ===")

for r in monthly:

    if (
        r["status"] != "calculated"
        or not r.get("primary_anchor_matches_B")
        or abs(r.get("C_minus_B", 0)) > 0.000001
        or r.get("B_severity") != r.get("C_severity")
        or any(
            not r[f"{symbol}_window_match"]
            or r[f"{symbol}_value_differences"]
            for symbol in (SMALL, LARGE, TIME)
        )
    ):
        print(r)

save_csv(
    "reports/bank_funding_source_audit.csv",
    source_audit,
)

save_csv(
    "reports/bank_funding_vintage_audit.csv",
    monthly,
)

stamp = datetime.now(timezone.utc).strftime(
    "%Y%m%dT%H%M%SZ"
)

out = Path(
    f"data/bank_funding_evidence_{stamp}.json"
)

out.write_text(json.dumps(
    evidence, default=str, sort_keys=True
))

print("\nEvidence:", out)

print("SHA256:", hashlib.sha256(
    out.read_bytes()
).hexdigest())

print("Database writes: NONE")
print("Production changes: NONE")
