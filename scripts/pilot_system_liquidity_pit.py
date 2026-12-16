"""Isolated point-in-time System Liquidity pilot."""

import os
import json
import time
import sqlite3

from pathlib import Path
from datetime import date, datetime, timedelta
from dataclasses import replace
from dotenv import dotenv_values


# Load only the FRED API key.
for path in [
    Path.cwd() / ".env",
    Path("/Users/fgjerstad/liquidity-monitor/.env"),
]:
    if os.getenv("FRED_API_KEY"):
        break

    if path.exists():
        key = dotenv_values(path).get("FRED_API_KEY")
        if key:
            os.environ["FRED_API_KEY"] = key

if not os.getenv("FRED_API_KEY"):
    raise SystemExit("FRED API key missing.")


# Create an isolated research database.
original = Path("data/liquidity.db").resolve()

if not original.is_file():
    raise SystemExit("Original database not found.")

stamp = datetime.now().strftime("%Y%m%d_%H%M%S")

research = original.parent / (
    f"liquidity_pit_pilot_{stamp}.db"
)

if research.exists():
    raise SystemExit("Research database already exists.")

source = sqlite3.connect(
    original.as_uri() + "?mode=ro",
    uri=True,
)

destination = sqlite3.connect(research)

try:
    source.backup(destination)
finally:
    destination.close()
    source.close()

# Explicitly prevent Cloud SQL selection.
# Set these before importing application modules.
os.environ["INSTANCE_UNIX_SOCKET"] = ""
os.environ["DATABASE_URL"] = f"sqlite:///{research}"

from backend.database.connection import (
    engine,
    get_session,
)
from backend.catalog.series import get_series
from backend.services.provider_refresh import (
    refresh_fred_vintage_series,
)
from backend.scoring.system_liquidity_pit import (
    calculate_pit_system_liquidity,
)
from backend.metrics.system_liquidity import (
    system_liquidity_history_metrics,
)
from backend.scoring.factors import (
    score_system_liquidity,
)

# Verify that the application is connected
# exclusively to the new research database.
if engine.url.get_backend_name() != "sqlite":
    raise SystemExit("SAFETY STOP: Not SQLite.")

if Path(engine.url.database).resolve() != research:
    raise SystemExit(
        "SAFETY STOP: Wrong database selected."
    )

print("=== DATABASE SAFETY CHECK ===")
print("Original:", original)
print("Research:", research)
print("Database isolation: VERIFIED")


rrp_definition = replace(
    get_series("on_rrp"),
    provider="fred",
    external_id="RRPONTSYD",
    source_units="Billions of US Dollars",
    transform=None,
)

definitions = [
    get_series("reserve_balances"),
    get_series("tga"),
    get_series("tga_weekly_average"),
    rrp_definition,
    get_series("fed_primary_credit"),
]

replay_dates = [
    date(2019, 9, 18),
    date(2023, 3, 10),
]

# Ensure the requested vintages do not already exist.
with sqlite3.connect(research) as conn:

    for replay_date in replay_dates:

        vintage = replay_date - timedelta(days=1)

        for definition in definitions:

            count = conn.execute("""
                SELECT COUNT(v.id)
                FROM observation_vintages v
                JOIN indicators i
                  ON i.id = v.indicator_id
                WHERE i.symbol = ?
                  AND v.vintage_date = ?
            """, (
                definition.symbol,
                vintage.isoformat(),
            )).fetchone()[0]

            if count:
                raise SystemExit(
                    f"Existing vintage found: "
                    f"{definition.symbol} {vintage}. "
                    "Review before proceeding."
                )


for replay_date in replay_dates:

    vintage = replay_date - timedelta(days=1)

    print("\n" + "=" * 70)
    print("REPLAY DATE:", replay_date)
    print("VINTAGE DATE:", vintage)
    print("=" * 70)

    for definition in definitions:

        try:
            result = refresh_fred_vintage_series(
                definition=definition,
                vintage_date=vintage,
                observation_count=(
                    400
                    if definition.symbol == "on_rrp"
                    else 60
                ),
            )

            print(
                f"{definition.symbol}: "
                f"received={result.received}, "
                f"inserted={result.inserted}, "
                f"skipped={result.skipped}"
            )

        except Exception as exc:
            raise SystemExit(
                f"Backfill failed: "
                f"{definition.symbol} "
                f"{type(exc).__name__}"
            ) from None

        finally:
            time.sleep(0.75)

    print("\n=== POINT-IN-TIME RESULT ===")

    with get_session() as session:
        result = calculate_pit_system_liquidity(
            session,
            replay_date,
        )

    print(json.dumps(result, indent=2))

    print("\n=== ORIGINAL VS POINT-IN-TIME ===")

    for variant in ("legacy", "buffer"):

        try:
            old = system_liquidity_history_metrics(
                as_of_date=replay_date,
                proxy_variant=variant,
            )

            old_score = score_system_liquidity(
                float(old.percentile_52_week),
                float(old.four_week_change_billions),
                float(old.thirteen_week_change_billions),
            )

            new = result[variant]

            print(f"\nModel: {variant}")
            print(
                "Original anchor:",
                old.observation_date,
            )
            print(
                "PIT anchor:",
                result["observation_date"],
            )

            print(
                "Original proxy:",
                old.current_proxy_billions,
            )
            print(
                "PIT proxy:",
                new["current_billions"],
            )

            print(
                f"Original percentile: "
                f"{old.percentile_52_week:.4f}"
            )
            print(
                f"PIT percentile: "
                f"{new['percentile_52w']:.4f}"
            )

            print(f"Original score: {old_score:.6f}")
            print(f"PIT score: {new['score']:.6f}")
            print(
                f"Score difference: "
                f"{new['score'] - old_score:+.6f}"
            )

        except Exception as exc:
            print(
                f"Original comparison unavailable: "
                f"{type(exc).__name__}"
            )

print("\n=== PILOT COMPLETE ===")
print("Research database:", research)
print("Original database writes: NONE")
print("Cloud SQL writes: NONE")
print("Production changes: NONE")
