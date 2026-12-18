"""Weekly point-in-time System Liquidity reconstruction.

Reuses the frozen monthly research database.
Writes exclusively to an isolated weekly research database.
"""

import os
import json
import time
import hashlib
import sqlite3
import pandas as pd

from pathlib import Path
from collections import Counter
from datetime import date, timedelta, datetime, timezone
from dataclasses import replace
from dotenv import dotenv_values


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


R = Path("reports")

SOURCE = Path(
    "data/liquidity_pit_baseline_20261216.db"
).resolve(strict=True)

RESEARCH = Path(
    "data/liquidity_pit_weekly.db"
).resolve()

ORIGINAL = Path("data/liquidity.db").resolve()

ORIGIN = Path(
    "data/liquidity_pit_weekly_origin.json"
)

PANEL = R / "integrated_weekly_seven_factors.csv"

MONTHLY = R / "system_liquidity_pit_monthly.csv"

source_hash = sha256(SOURCE)

assert source_hash == (
    "5ec10218091c060ada09d88f1451d6a3"
    "40304363ee98b936a7a84b7849023fba"
)

assert sha256(PANEL) == (
    "44b26b703a6b42e74cfc0fcb708b9d6"
    "f1f9b8bac59d26d483ab16dcec73e3f76"
)

monthly_manifest = json.loads(
    (R / "system_liquidity_pit_manifest.json").read_bytes()
)

assert sha256(MONTHLY) == (
    monthly_manifest["calibration_sha256"]
)

assert RESEARCH not in (SOURCE, ORIGINAL)

# Load only the required API credential.

if not os.getenv("FRED_API_KEY"):

    for path in [
        Path(".env"),
        Path.home() / "liquidity-monitor" / ".env",
    ]:

        if path.exists():

            key = dotenv_values(path).get("FRED_API_KEY")

            if key:
                os.environ["FRED_API_KEY"] = key
                break

assert os.getenv("FRED_API_KEY"), "Missing FRED API key"


# =====================================================
# ISOLATED RESEARCH DATABASE
# =====================================================

if RESEARCH.exists():

    assert ORIGIN.exists(), "Missing research DB provenance"

    provenance = json.loads(ORIGIN.read_bytes())

    assert provenance["source_sha256"] == source_hash
    assert provenance["research_database"] == str(RESEARCH)

    print("Resuming weekly research database.")

else:

    temporary = RESEARCH.with_suffix(".tmp")

    assert not temporary.exists(), (
        "Unfinished database copy requires inspection"
    )

    with sqlite3.connect(
        SOURCE.as_uri() + "?mode=ro",
        uri=True,
    ) as src:

        with sqlite3.connect(temporary) as dst:
            src.backup(dst)

    temporary.replace(RESEARCH)

    ORIGIN.write_text(json.dumps({
        "source_database": str(SOURCE),
        "source_sha256": source_hash,
        "research_database": str(RESEARCH),
        "created_at": datetime.now(timezone.utc).isoformat(),
    }, indent=2) + "\n")

    print("Created isolated weekly research database.")

for protected in (SOURCE, ORIGINAL):

    if protected.exists():

        assert not os.path.samefile(
            RESEARCH, protected
        ), "Unsafe database identity"

os.environ["INSTANCE_UNIX_SOCKET"] = ""
os.environ["DATABASE_URL"] = f"sqlite:///{RESEARCH}"

# Import database-dependent modules only after isolation.

from backend.database.connection import engine, get_session

from backend.catalog.series import get_series

from backend.services.provider_refresh import (
    refresh_fred_vintage_series,
)

from backend.scoring.system_liquidity_pit import (
    calculate_pit_system_liquidity,
)

assert engine.url.get_backend_name() == "sqlite"

assert Path(engine.url.database).resolve() == RESEARCH

print("Database isolation: VERIFIED")
print("Research database:", RESEARCH)


# =====================================================
# COMMON WEEKLY SCHEDULE
# =====================================================

panel = pd.read_csv(PANEL)

assert len(panel) == 410
assert panel["evaluation_date"].is_unique

dates = sorted(
    date.fromisoformat(d)
    for d in panel["evaluation_date"]
)

print("\n=== WEEKLY SCHEDULE ===")

print("Assessments:", len(dates))
print("First:", dates[0])
print("Last:", dates[-1])


# =====================================================
# ORIGINAL VALIDATED SERIES DEFINITIONS
# =====================================================

rrp = replace(
    get_series("on_rrp"),
    provider="fred",
    external_id="RRPONTSYD",
    source_units="Billions of US Dollars",
    transform=None,
)

definitions = [
    get_series("reserve_balances"),
    get_series("tga"),
    rrp,
    get_series("tga_weekly_average"),
]

for definition in definitions:

    print(
        definition.symbol,
        definition.external_id,
        definition.transform,
    )


def vintage_count(symbol, vintage):

    with sqlite3.connect(
        RESEARCH.as_uri() + "?mode=ro",
        uri=True,
    ) as conn:

        return conn.execute("""
            SELECT COUNT(v.id)
            FROM observation_vintages v
            JOIN indicators i ON i.id = v.indicator_id
            WHERE i.symbol = ?
              AND v.vintage_date = ?
              AND v.observation_date <= ?
        """, (
            symbol,
            vintage.isoformat(),
            vintage.isoformat(),
        )).fetchone()[0]


def safe_error(exc):

    return str(exc).replace(
        os.environ["FRED_API_KEY"],
        "[REDACTED]",
    )[:500]


counts = Counter()
rows = []

OUT = R / "system_liquidity_weekly_pit_research.csv"


def checkpoint():

    temporary = OUT.with_suffix(".tmp")

    pd.DataFrame(rows).to_csv(
        temporary, index=False
    )

    temporary.replace(OUT)


# =====================================================
# EXACT WEEKLY VINTAGE RECONSTRUCTION
# =====================================================

for number, assessment in enumerate(dates, start=1):

    vintage = assessment - timedelta(days=1)

    errors = []

    for definition in definitions:

        symbol = definition.symbol

        target_count = (
            400 if symbol == "on_rrp" else 60
        )

        minimum_count = (
            240 if symbol == "on_rrp" else 52
        )

        existing = vintage_count(symbol, vintage)

        # The calculation engine subsequently verifies
        # the exact dates and ON RRP freshness.

        if existing >= minimum_count:

            counts["reused"] += 1
            continue

        for attempt in range(3):

            try:

                stored = refresh_fred_vintage_series(
                    definition=definition,
                    vintage_date=vintage,
                    observation_count=target_count,
                )

                counts["retrieved"] += 1

                counts["inserted_observations"] += (
                    stored.inserted
                )

                break

            except Exception as exc:

                if attempt == 2:

                    errors.append(
                        f"{symbol}: {safe_error(exc)}"
                    )

                    counts["failed"] += 1

                else:

                    time.sleep(2 ** (attempt + 1))

            finally:

                time.sleep(1.25)

    row = {
        "evaluation_date": str(assessment),
        "vintage_date": str(vintage),
        "status": "pit_unavailable",
        "backfill_errors": " | ".join(errors),
        "research_only": True,
        "intraday_publication_verified": False,
    }

    try:

        with get_session() as session:

            pit = calculate_pit_system_liquidity(
                session,
                assessment,
            )

        assert pit["observations_used"] == 52

        row["pit_anchor"] = pit["observation_date"]
        row["pit_weeks"] = pit["observations_used"]

        row["source_age_days"] = (
            assessment
            - date.fromisoformat(pit["observation_date"])
        ).days

        for label, variant in [
            ("B", "legacy"),
            ("D", "buffer"),
        ]:

            m = pit[variant]

            row[f"{label}_score"] = m["score"]

            row[f"{label}_proxy"] = (
                m["current_billions"]
            )

            row[f"{label}_percentile"] = (
                m["percentile_52w"]
            )

            row[f"{label}_change_4w"] = (
                m["change_4w_billions"]
            )

            row[f"{label}_change_13w"] = (
                m["change_13w_billions"]
            )

        for name, value in (
            pit["treasury_cash_flow"].items()
        ):

            row[f"cash_{name}"] = value

        row["D_minus_B"] = (
            row["D_score"] - row["B_score"]
        )

        row["methodology_composite_effect"] = (
            .15 * row["D_minus_B"]
        )

        row["status"] = "pit_available"

    except Exception as exc:

        row["pit_error"] = safe_error(exc)

    rows.append(row)

    if number % 10 == 0 or number == len(dates):

        checkpoint()

        print(
            f"Completed {number}/{len(dates)}",
            dict(counts),
            "latest status:", row["status"],
            flush=True,
        )

x = pd.DataFrame(rows)

checkpoint()

print("\n=== WEEKLY RECONSTRUCTION COVERAGE ===")

print(x["status"].value_counts())
print("Vintage requests:", dict(counts))

print("\nUnavailable assessments:")

print(x.loc[
    x["status"] != "pit_available"
].to_string(index=False))

valid = x.loc[
    x["status"] == "pit_available"
].copy()

assert len(valid) > 0


# =====================================================
# RECONCILE WITH FROZEN MONTHLY RESULTS
# =====================================================

monthly = pd.read_csv(MONTHLY)

assert len(monthly) == 95

matched = valid.merge(
    monthly[[
        "evaluation_date",
        "pit_anchor",
        "B_score",
        "D_score",
        "B_proxy",
        "D_proxy",
    ]],
    on="evaluation_date",
    suffixes=("_weekly", "_monthly"),
    validate="one_to_one",
)

print("\n=== MONTHLY CROSS-CHECK ===")

print("Matched assessments:", len(matched))

assert len(matched) > 0

assert (
    matched["pit_anchor_weekly"]
    == matched["pit_anchor_monthly"]
).all()

for column in [
    "B_score",
    "D_score",
    "B_proxy",
    "D_proxy",
]:

    diff = (
        matched[f"{column}_weekly"]
        - matched[f"{column}_monthly"]
    ).abs()

    print(
        column,
        "maximum discrepancy:", diff.max(),
    )

    assert diff.max() <= 1e-6

print("\n=== SYSTEM LIQUIDITY DISTRIBUTION ===")

for field in [
    "B_score",
    "D_score",
]:

    v = valid[field]

    print(
        field,
        "mean=", v.mean(),
        "std=", v.std(ddof=0),
        "max=", v.max(),
        ">=50=", (v >= 50).sum(),
    )

print("\nObservation ages:")

print(
    valid["source_age_days"]
    .value_counts().sort_index()
)

print("\nModel D minus Model B:")

diff = valid["D_minus_B"]

print("Mean difference:", diff.mean())
print("Mean absolute difference:", diff.abs().mean())
print("Maximum absolute difference:", diff.abs().max())

print("\nTreasury cash-flow availability:")

if "cash_available" in valid:

    print(valid["cash_available"].value_counts())

if "cash_cash_flow_flag" in valid:

    print("\nCash-flow flags:")
    print(valid["cash_cash_flow_flag"].value_counts(
        dropna=False
    ))

columns = [
    "evaluation_date",
    "pit_anchor",
    "B_score",
    "D_score",
    "D_proxy",
    "D_percentile",
    "D_change_4w",
    "D_change_13w",
]

print("\n=== JUNE-SEPTEMBER 2019 ===")

print(valid.loc[
    valid["evaluation_date"].between(
        "2019-06-01", "2019-09-30"
    ),
    columns,
].round(3).to_string(index=False))

print("\n=== HIGHEST MODEL D SCORES ===")

print(
    valid.nlargest(15, "D_score")[columns]
    .round(3).to_string(index=False)
)

engine.dispose()

# Verify the frozen source remains unchanged.

assert sha256(SOURCE) == source_hash

manifest = {
    "stage": "system_liquidity_weekly_pit",
    "assessments": len(x),
    "available_assessments": len(valid),
    "monthly_overlap": len(matched),
    "monthly_reconciliation_verified": True,
    "selected_model": "D",
    "alternative_model": "B",
    "weighted_treasury_cash_flow": False,
    "assessment_cutoff": "09:00 America/New_York",
    "vintage_policy": "previous calendar day",
    "source_database_sha256": source_hash,
    "weekly_research_database": str(RESEARCH),
    "weekly_research_database_sha256": sha256(RESEARCH),
    "report_sha256": sha256(OUT),
    "request_counts": dict(counts),
    "source_database_modified": False,
    "intraday_publication_verified": False,
    "production_changed": False,
    "research_only": True,
}

manifest_path = R / (
    "system_liquidity_weekly_pit_manifest.json"
)

manifest_path.write_text(
    json.dumps(manifest, indent=2) + "\n"
)

print("\n=== WEEKLY CALIBRATION COMPLETE ===")
print("Report:", OUT)
print("SHA256:", sha256(OUT))
print("Manifest:", manifest_path)
print("Frozen source database: UNCHANGED")
print("Production changes: NONE")

assert len(valid) == 410, (
    "Incomplete coverage: inspect unavailable assessments"
)

assert len(matched) == 94
