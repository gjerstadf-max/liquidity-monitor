"""Weekly point-in-time Bank Funding reconstruction."""

import os
import json
import time
import hashlib
import httpx
import pandas as pd

from pathlib import Path
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from dotenv import dotenv_values

from backend.scoring.factors import score_bank_funding

EVIDENCE = Path(
    "data/bank_funding_evidence_20261217T194226Z.json"
)

assert hashlib.sha256(EVIDENCE.read_bytes()).hexdigest() == (
    "a31f3f67ef61d5c5589ef1ed0df762700"
    "bac0ba7a8d2a3b991adde8e07201f91"
)

evidence = json.loads(EVIDENCE.read_bytes())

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

CACHE = Path("data/bank_funding_weekly_vintages")
CACHE.mkdir(parents=True, exist_ok=True)

counts = {
    "monthly_evidence": 0,
    "cached": 0,
    "downloaded": 0,
}


def get_payload(client, symbol, cutoff, start):

    cutoff_string = str(cutoff)

    existing = evidence["vintages"].get(
        cutoff_string, {}
    ).get(symbol)

    if existing is not None:

        counts["monthly_evidence"] += 1

        return existing["payload"]

    path = CACHE / f"{symbol}_{cutoff}.json"

    if path.exists():

        saved = json.loads(path.read_bytes())

        assert saved["series_id"] == SERIES[symbol]
        assert saved["vintage_date"] == cutoff_string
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
                    "realtime_start": cutoff_string,
                    "realtime_end": cutoff_string,
                    "observation_start": str(start),
                    "observation_end": cutoff_string,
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

            assert len(payload["observations"]) == int(
                payload["count"]
            )

            saved = {
                "series_id": SERIES[symbol],
                "vintage_date": cutoff_string,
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


def normalize(symbol, payload, cutoff):

    rows = payload["observations"]

    assert len(rows) == int(payload["count"])

    values = {}

    for r in rows:

        if r["value"] == ".":
            continue

        d = date.fromisoformat(r["date"])

        assert d <= cutoff
        assert d.weekday() == 2
        assert d not in values

        value = Decimal(r["value"])

        if symbol == PRIMARY:
            value /= Decimal("1000")

        assert value.is_finite()
        assert value >= 0

        values[d] = value

    return values


def change(series, anchor, weeks):

    previous = anchor - timedelta(weeks=weeks)

    if anchor not in series or previous not in series:
        return None

    if series[previous] <= 0:
        return None

    return float(
        (series[anchor] / series[previous] - 1) * 100
    )


def severity(primary, small, relative):

    if primary >= .75:
        return "Critical"

    if primary >= .50 or (
        primary >= .25
        and (small <= -1 or relative <= -2.5)
    ):
        return "Warning"

    if primary >= .10 or (
        small <= -2 and relative <= -1.5
    ):
        return "Watch"

    return "Normal"


# Select the last available assessment of each ISO week.

funding = pd.read_csv(
    "reports/funding_repo_daily_research.csv"
)

assert len(funding) == 1969

funding["evaluation_date"] = pd.to_datetime(
    funding["evaluation_date"]
)

funding = funding.sort_values("evaluation_date")

iso = funding["evaluation_date"].dt.isocalendar()

funding["iso_year"] = iso.year
funding["iso_week"] = iso.week

weekly = funding.groupby(
    ["iso_year", "iso_week"],
    sort=True,
).tail(1)

print("=== WEEKLY ASSESSMENT SCHEDULE ===")

print("Weekly assessments:", len(weekly))
print("First:", weekly["evaluation_date"].min())
print("Last:", weekly["evaluation_date"].max())

print("Assessment weekdays:")

print(
    weekly["evaluation_date"]
    .dt.day_name().value_counts()
)

results = []

with httpx.Client(timeout=60) as client:

    for i, (_, base) in enumerate(
        weekly.iterrows(), start=1
    ):

        assessment = base["evaluation_date"].date()

        cutoff = assessment - timedelta(days=1)

        # Match the window used in the monthly audit.
        start = assessment - timedelta(days=140)

        data = {}

        for symbol in SERIES:

            payload = get_payload(
                client, symbol, cutoff, start
            )

            data[symbol] = normalize(
                symbol, payload, cutoff
            )

        p = data[PRIMARY]
        s = data[SMALL]
        l = data[LARGE]
        t = data[TIME]

        row = {
            "evaluation_date": str(assessment),
            "vintage_date": str(cutoff),
            "funding_score": base["funding_score"],
            "repo_score": base["repo_score"],
            "status": "unavailable",
            "daily_vintage_retrieved": True,
            "intraday_publication_verified": False,
            "research_only": True,
        }

        common = set(s) & set(l)

        if not p or not common:

            results.append(row)
            continue

        pd_ = max(p)
        dd = max(common)

        required = {
            dd - timedelta(weeks=w)
            for w in range(14)
        }

        if not required <= common:

            row["error"] = "Incomplete weekly deposit history"
            results.append(row)
            continue

        pv = p[pd_]
        sv = s[dd]
        lv = l[dd]

        assert sv > 0 and lv > 0

        ratio = float(
            pv / (sv + lv) * 100
        )

        s1 = change(s, dd, 1)
        s4 = change(s, dd, 4)
        s13 = change(s, dd, 13)

        l1 = change(l, dd, 1)
        l4 = change(l, dd, 4)
        l13 = change(l, dd, 13)

        relative = s4 - l4

        primary_only = score_bank_funding(
            ratio, 0, 0
        )

        deposit_only = score_bank_funding(
            0, s4, relative
        )

        score = score_bank_funding(
            ratio, s4, relative
        )

        time_share = (
            float(t[dd] / sv * 100)
            if dd in t else None
        )

        previous_deposit_date = (
            dd - timedelta(weeks=4)
        )

        previous_time_share = (
            float(
                t[previous_deposit_date]
                / s[previous_deposit_date] * 100
            )
            if previous_deposit_date in t
            else None
        )

        time_share_change = (
            time_share - previous_time_share
            if time_share is not None
            and previous_time_share is not None
            else None
        )

        row.update({
            "status": "calculated",

            "primary_date": str(pd_),
            "deposit_date": str(dd),

            "primary_age_days":
                (assessment-pd_).days,

            "deposit_age_days":
                (assessment-dd).days,

            "deposit_dates_aligned":
                max(s) == max(l),

            "primary_credit_bn": float(pv),

            "primary_credit_ratio_pct": ratio,

            "small_deposits_bn": float(sv),
            "large_deposits_bn": float(lv),

            "small_1w_pct": s1,
            "small_4w_pct": s4,
            "small_13w_pct": s13,

            "large_1w_pct": l1,
            "large_4w_pct": l4,
            "large_13w_pct": l13,

            "relative_4w_pp": relative,

            "small_time_deposits_4w_pct":
                change(t, dd, 4),

            "small_time_deposit_share_pct":
                time_share,

            "small_time_deposit_share_change_4w_pp":
                time_share_change,

            "primary_only_score": primary_only,

            "deposit_only_score": deposit_only,

            "deposit_increment_after_cap":
                score - primary_only,

            "bank_funding_score": score,

            "severity":
                severity(ratio, s4, relative),

            "composite_contribution":
                .10 * score,
        })

        results.append(row)

        if i % 10 == 0 or i == len(weekly):

            print(
                f"Completed {i}/{len(weekly)}",
                counts,
                flush=True,
            )

x = pd.DataFrame(results)

print("\n=== RECONSTRUCTION COVERAGE ===")

print(x["status"].value_counts())
print("Source requests:", counts)

valid = x.loc[
    x["status"] == "calculated"
].copy()

print("\n=== SCORE DISTRIBUTION ===")

for field in [
    "bank_funding_score",
    "primary_only_score",
    "deposit_only_score",
]:

    v = valid[field]

    print(
        field,
        "mean=", v.mean(),
        "std=", v.std(ddof=0),
        "max=", v.max(),
        "positive=", (v > 0).sum(),
    )

print("\nSeverity:")
print(valid["severity"].value_counts())

print("\nPrimary observation age:")
print(valid["primary_age_days"].value_counts().sort_index())

print("\nDeposit observation age:")
print(valid["deposit_age_days"].value_counts().sort_index())

print("\n=== MONTHLY VINTAGE CROSS-CHECK ===")

monthly = pd.read_csv(
    "reports/bank_funding_vintage_audit.csv"
)

matched = valid.merge(
    monthly[[
        "evaluation_date",
        "C_score",
        "C_primary_date",
        "C_deposit_date",
    ]],
    on="evaluation_date",
    validate="one_to_one",
)

differences = (
    matched["bank_funding_score"] - matched["C_score"]
).abs()

print("Matched monthly assessments:", len(matched))

print("Maximum score discrepancy:",
      differences.max())

assert len(matched) > 0
assert differences.max() <= .000001

assert (
    matched["primary_date"]
    == matched["C_primary_date"]
).all()

assert (
    matched["deposit_date"]
    == matched["C_deposit_date"]
).all()

columns = [
    "evaluation_date",
    "primary_date",
    "deposit_date",
    "primary_credit_bn",
    "primary_credit_ratio_pct",
    "small_4w_pct",
    "relative_4w_pp",
    "primary_only_score",
    "deposit_only_score",
    "bank_funding_score",
    "severity",
]

print("\n=== HIGHEST WEEKLY SCORES ===")

print(
    valid.nlargest(20, "bank_funding_score")[columns]
    .round(4).to_string(index=False)
)

print("\n=== DEPOSIT WATCH WITHOUT PRIMARY CREDIT WATCH ===")

deposit_watch = valid.loc[
    (valid["primary_credit_ratio_pct"] < .10)
    & (valid["small_4w_pct"] <= -2)
    & (valid["relative_4w_pp"] <= -1.5)
]

print("Assessments:", len(deposit_watch))

print(
    deposit_watch[columns]
    .round(4).to_string(index=False)
)

print("\n=== MARCH-APRIL 2023 ===")

period = valid.loc[
    valid["evaluation_date"].between(
        "2023-02-01", "2023-04-30"
    )
]

print(
    period[columns].round(4)
    .to_string(index=False)
)

out = Path(
    "reports/bank_funding_weekly_pit_research.csv"
)

x.to_csv(out, index=False)

print("\nReport:", out)

print("SHA256:", hashlib.sha256(
    out.read_bytes()
).hexdigest())

print("Database writes: NONE")
print("Production changes: NONE")
