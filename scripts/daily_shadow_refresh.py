"""Local daily collection and integrated shadow assessment."""

import argparse
import hashlib
import json
import os
import sqlite3
import time as clock

from contextlib import closing
from dataclasses import asdict, replace
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
from dotenv import dotenv_values

ET = ZoneInfo("America/New_York")

VINTAGE_SPECS = {
    "reserve_balances": 60,
    "on_rrp": 400,
    "tga": 60,
    "tga_weekly_average": 60,
    "cp_aa_nonfinancial_30d": 180,
    "cp_a2p2_nonfinancial_30d": 180,
    "central_bank_liquidity_swaps": 30,
    "fima_repo": 30,
    "fed_primary_credit": 30,
    "bank_deposits_small": 30,
    "bank_deposits_large": 30,
    "bank_large_time_deposits_small": 30,
}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save_json(path, payload):

    with path.open("x") as f:

        json.dump(
            payload, f,
            indent=2,
            default=str,
            allow_nan=False,
        )

    return sha(path)


def load_fred_key():

    if os.environ.get("FRED_API_KEY"):
        return

    for path in (
        Path.cwd() / ".env",
        Path.home() / "liquidity-monitor" / ".env",
    ):

        if path.is_file():

            key = dotenv_values(path).get("FRED_API_KEY")

            if key:
                os.environ["FRED_API_KEY"] = key
                return

    raise RuntimeError("FRED API key missing")


def collect_vintages(vintage):

    from backend.catalog.series import get_series
    from backend.services.provider_refresh import (
        refresh_fred_vintage_series,
    )

    results = {}

    for symbol, count in VINTAGE_SPECS.items():

        definition = get_series(symbol)

        if symbol == "on_rrp":

            definition = replace(
                definition,
                provider="fred",
                external_id="RRPONTSYD",
                source_units="Billions of US Dollars",
                transform=None,
            )

        for attempt in range(1, 4):

            try:

                stored = refresh_fred_vintage_series(
                    definition=definition,
                    vintage_date=vintage,
                    observation_count=count,
                )

                results[symbol] = {
                    "success": True,
                    "inserted": stored.inserted,
                }

                print(symbol, "| PASS")

                break

            except Exception as exc:

                results[symbol] = {
                    "success": False,
                    "error": type(exc).__name__,
                }

                print(
                    symbol,
                    "| Attempt:", attempt,
                    "| Error:", type(exc).__name__,
                )

                if attempt < 3:
                    clock.sleep(5)

            finally:
                clock.sleep(1.25)

    return results


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--date",
        type=date.fromisoformat,
        default=datetime.now(ET).date(),
    )

    parser.add_argument(
        "--skip-market-refresh",
        action="store_true",
    )

    parser.add_argument(
        "--baseline-auctions",
        type=Path,
        required=True,
    )

    parser.add_argument(
        "--output",
        type=Path,
        default=None,
    )

    args = parser.parse_args()

    now = datetime.now(ET)
    assessment = args.date

    if assessment != now.date():
        raise RuntimeError(
            "Daily runner requires today's Eastern date"
        )

    if now.time() < time(9, 15):
        raise RuntimeError(
            "Reference-rate publication cutoff not reached"
        )

    db = Path("data/liquidity.db").resolve()

    assert args.baseline_auctions.is_file()

    stamp = datetime.now(timezone.utc).strftime(
        "%Y%m%dT%H%M%S%fZ"
    )

    from backend.services.shadow_runtime import (
        cloud_mode,
        configured_engine,
        archive_bytes,
        capture_observations,
    )

    cloud = cloud_mode()

    if cloud and args.skip_market_refresh:
        raise RuntimeError(
            "Cloud runs require market-data refresh"
        )

    load_fred_key()

    engine = configured_engine()

    from backend.services.freshness import is_fed_business_day

    Path("data").mkdir(exist_ok=True)
    Path("reports").mkdir(exist_ok=True)

    print("Database backend:", engine.url.get_backend_name())

    if not is_fed_business_day(assessment):
        print("Nonbusiness day. Assessment skipped.")
        return 0

    if not cloud:
        backup = Path(
            f"data/liquidity_before_shadow_{stamp}.db"
        )

        assert not backup.exists()

        with closing(sqlite3.connect(
            db.as_uri() + "?mode=ro", uri=True
        )) as src:

            with closing(sqlite3.connect(backup)) as dst:

                src.backup(dst)

                assert dst.execute(
                    "PRAGMA integrity_check"
                ).fetchone()[0] == "ok"

        print("Database backup:", backup)

    from backend.services.market_data_refresh import (
        refresh_market_data,
    )

    refresh_status = "skipped"

    if not args.skip_market_refresh:

        print("\n=== MARKET DATA REFRESH ===")

        refresh_result = refresh_market_data()
        refresh_status = refresh_result.status

        print("Market refresh status:", refresh_status)

    vintage = assessment - timedelta(days=1)

    print("\n=== EXACT VINTAGE COLLECTION ===")
    print("Vintage:", vintage)

    vintages = collect_vintages(vintage)

    successful = sum(
        r["success"] for r in vintages.values()
    )

    print("Successful vintage collections:", successful, "/ 12")

    from backend.collectors.treasury_fiscaldata_v2 import (
        fetch_fiscaldata_v2_bill_rows,
        parse_fiscaldata_v2_bill,
    )

    print("\n=== TREASURY AUCTION COLLECTION ===")

    with httpx.Client(timeout=60) as client:

        rows = fetch_fiscaldata_v2_bill_rows(
            start_date=date(2017, 1, 3),
            client=client,
        )

    records = [
        asdict(parse_fiscaldata_v2_bill(row))
        for row in rows
    ]

    old_rows = json.loads(
        args.baseline_auctions.read_text()
    )["rows"]

    old = [
        asdict(parse_fiscaldata_v2_bill(row))
        for row in old_rows
    ]

    def identities(items):

        return {
            (r["cusip"], r["auction_date"])
            for r in items
        }

    assert len(identities(records)) == len(records)

    missing = identities(old) - identities(records)

    if missing:
        raise RuntimeError(
            f"Missing historical auction identities: {len(missing)}"
        )

    auction_path = Path(
        f"data/treasury_fiscaldata_v2_live_{stamp}.json"
    )

    auction_hash = save_json(
        auction_path,
        {
            "retrieved_at": datetime.now(
                timezone.utc
            ).isoformat(),
            "source": "Treasury FiscalData V2",
            "start_date": "2017-01-03",
            "rows": rows,
        },
    )

    print("Auction records:", len(records))
    print("New identities:", len(
        identities(records) - identities(old)
    ))

    print("Auction evidence:", auction_path)

    # Open a fresh read-only connection after collection.
    # Avoid retaining an earlier database transaction.

    engine.dispose()

    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from backend.scoring.integrated_shadow import (
        calculate_integrated_shadow,
    )

    if cloud:

        reader = engine

    else:

        reader = create_engine(
            "sqlite://",
            creator=lambda: sqlite3.connect(
                db.as_uri() + "?mode=ro",
                uri=True,
            ),
        )

    try:

        with reader.connect() as connection:

            if cloud:

                connection = connection.execution_options(
                    isolation_level="REPEATABLE READ"
                )

                connection.exec_driver_sql(
                    "SET TRANSACTION READ ONLY"
                )

            else:

                connection.exec_driver_sql("BEGIN")

            with Session(bind=connection) as session:

                result = calculate_integrated_shadow(
                    session,
                    assessment,
                    records,
                )

                observation_evidence = capture_observations(
                    session,
                    assessment,
                )

    finally:
        reader.dispose()

    print(
        "Archived ordinary observations:",
        observation_evidence["ordinary_count"],
    )

    print(
        "Archived exact vintage observations:",
        observation_evidence["exact_vintage_count"],
    )

    print("\n=== INTEGRATED DAILY ASSESSMENT ===")

    for name, factor in result["factors"].items():

        print(
            name,
            "| Score:", factor["score"],
            "| Date:", factor.get("observation_date"),
            "| Error:", factor.get("error"),
        )

    complete = (
        result["complete"]
        and successful == len(VINTAGE_SPECS)
        and refresh_status in ("complete", "skipped")
    )

    output = args.output or Path(
        f"reports/liquidity_daily_shadow_{assessment}_{stamp}.json"
    )

    fingerprint = save_json(
        output,
        {
            "version": "daily-shadow-refresh-v1",
            "generated_at": datetime.now(
                timezone.utc
            ).isoformat(),
            "assessment_is_reconstructed": True,
            "research_only": True,
            "production_changed": False,
            "market_refresh_skipped":
                args.skip_market_refresh,
            "collection_complete": complete,
            "vintage_collection": vintages,
            "market_refresh_status": refresh_status,
            "database_backend": engine.url.get_backend_name(),
            "cloud_execution": os.environ.get(
                "CLOUD_RUN_EXECUTION"
            ),
            "source_archive": {
                "treasury_auctions": archive_bytes(
                    auction_path.read_bytes()
                ),
                "observations": observation_evidence,
            },
            "auction_evidence": str(auction_path),
            "auction_evidence_sha256": auction_hash,
            "assessment": result,
        },
    )

    print("\n=== DAILY RUN SUMMARY ===")
    print("Assessment:", assessment)
    print("Composite:", result["score"])
    print("Coverage:", result["coverage"])
    print("Complete:", complete)
    print("Missing factors:", result["missing_factors"])
    print("Evidence:", output)
    print("SHA256:", fingerprint)
    print("Cloud database mode:", cloud)
    print("AI calls: NONE")

    if complete:
        print("DAILY SHADOW RUN: PASS")
        return 0

    print("DAILY SHADOW RUN: INCOMPLETE")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
