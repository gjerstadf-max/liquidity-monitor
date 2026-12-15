#!/usr/bin/env python3
"""Insert-only/upsert-normal FRED WTREGEN history using the existing provider.

Local SQLite only. Use after install_wtre_gen_db_v2.py. Creates a SQLite
backup before seeding/refreshing. DO NOT run in Cloud Run or against Cloud SQL.
"""
from __future__ import annotations

from datetime import datetime, timezone
import os
from pathlib import Path
import sqlite3

from dotenv import dotenv_values


def main():
    root = Path.cwd().resolve()
    local_db = (root / "data/liquidity.db").resolve()
    if not local_db.is_file():
        raise RuntimeError("Expected local data/liquidity.db not found")

    from backend.metrics import system_liquidity as sl
    with sl.get_session() as session:
        url = session.get_bind().url
    if not url.drivername.startswith("sqlite") or not url.database:
        raise RuntimeError(f"Refusing non-local SQLite connection: {url.drivername}")
    if Path(url.database).resolve() != local_db:
        raise RuntimeError(f"Refusing unexpected database: {url.database}")

    key = os.environ.get("FRED_API_KEY") or dotenv_values(
        str(root.parent / "liquidity-monitor/.env")
    ).get("FRED_API_KEY")
    if not key:
        raise RuntimeError("FRED_API_KEY missing")
    os.environ["FRED_API_KEY"] = key

    from backend.catalog.series import SYSTEM_LIQUIDITY_SERIES
    from backend.services.market_data_refresh import seed_database
    from backend.services.provider_refresh import refresh_fred_series

    matches = [definition for definition in SYSTEM_LIQUIDITY_SERIES
               if definition.symbol == "tga_weekly_average"]
    if len(matches) != 1 or matches[0].external_id != "WTREGEN":
        raise RuntimeError("Expected unique WTREGEN definition missing")

    backups = root / "data/backups"
    backups.mkdir(parents=True, exist_ok=True)
    destination = backups / (
        "liquidity_pre_wtregen_" +
        datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S") + ".db"
    )
    with sqlite3.connect(f"file:{local_db}?mode=ro", uri=True) as src:
        with sqlite3.connect(destination) as dst:
            src.backup(dst)
    print("Verified local SQLite:", local_db)
    print("Backup:", destination)

    seed_database()  # Same catalog seeding as the existing daily refresh
    result = refresh_fred_series(matches[0], observation_count=650)
    print("WTREGEN history refresh result:", result)

    with sl.get_session() as session:
        indicator = session.scalar(sl.select(sl.Indicator).where(
            sl.Indicator.symbol == "tga_weekly_average"))
        if indicator is None:
            raise RuntimeError("Catalog seeding did not create WTREGEN indicator")
        rows = session.scalars(sl.select(sl.Observation).where(
            sl.Observation.indicator_id == indicator.id
        ).order_by(sl.Observation.observation_date)).all()
    print("Stored WTREGEN weekly observations:", len(rows))
    print("First:", rows[0].observation_date if rows else "MISSING")
    print("Last:", rows[-1].observation_date if rows else "MISSING")
    if len(rows) < 400:
        raise RuntimeError("Insufficient WTREGEN history; inspect refresh output")
    print("Existing 'tga' and v1 source mappings were not edited.")


if __name__ == "__main__":
    main()
