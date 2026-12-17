"""Research-only historical repo source reconciliation."""

import json
import sqlite3
import hashlib

from pathlib import Path
from datetime import date, datetime, timezone
from decimal import Decimal
from dataclasses import asdict

from backend.collectors.nyfed import (
    fetch_reference_rate_history,
)

from backend.services.reference_rate_calendar import (
    is_reference_rate_business_day,
)

START = date(2018, 4, 2)
END = date(2026, 12, 10)

db = Path("data/liquidity.db").resolve()

target = Path(
    "data/repo_reference_evidence_20261216.json"
)

assert db.is_file()
assert not target.exists(), "Evidence file already exists"

fields = {
    "": "rate",
    "_volume": "volume_billions",
    "_p1": "percentile_1",
    "_p25": "percentile_25",
    "_p75": "percentile_75",
    "_p99": "percentile_99",
}

core = {
    "sofr",
    "tgcr",
    "bgcr",
    "obfr",
    "sofr_p25",
    "sofr_p75",
    "sofr_p99",
}

evidence = {
    "source": "Federal Reserve Bank of New York",
    "retrieved_at": datetime.now(timezone.utc).isoformat(),
    "start_date": str(START),
    "end_date": str(END),
    "research_only": True,
    "intraday_vintage_verified": False,
    "rates": {},
}

total_missing = 0
core_discrepancies = 0

with sqlite3.connect(
    db.as_uri() + "?mode=ro",
    uri=True,
) as conn:

    conn.execute("PRAGMA query_only = ON")

    def load_local(symbol):

        return {
            date.fromisoformat(day): Decimal(str(value))
            for day, value in conn.execute("""
                SELECT o.observation_date, o.value
                FROM observations o
                JOIN indicators i
                  ON i.id = o.indicator_id
                WHERE i.symbol = ?
                  AND o.observation_date >= ?
                  AND o.observation_date <= ?
            """, (
                symbol,
                str(START),
                str(END),
            ))
        }

    for symbol in ("sofr", "tgcr", "bgcr", "obfr"):

        print("\n=== SOURCE:", symbol.upper(), "===")

        records = {}

        for year in range(2018, 2027):

            rows = fetch_reference_rate_history(
                indicator_id=symbol,
                start_date=max(
                    START, date(year, 1, 1)
                ),
                end_date=min(
                    END, date(year, 12, 31)
                ),
                timeout_seconds=60,
            )

            for row in rows:

                day = row.observation_date

                assert day not in records
                assert START <= day <= END

                assert is_reference_rate_business_day(
                    symbol, day
                )

                records[day] = row

            print(year, len(rows), flush=True)

        expected_count = (
            2183 if symbol == "obfr" else 2171
        )

        assert len(records) == expected_count

        evidence["rates"][symbol] = [
            asdict(records[day])
            for day in sorted(records)
        ]

        selected_fields = (
            {"": "rate"}
            if symbol == "obfr"
            else fields
        )

        for suffix, field in selected_fields.items():

            series = symbol + suffix

            official = {
                day: getattr(row, field)
                for day, row in records.items()
                if getattr(row, field) is not None
            }

            local = load_local(series)

            missing = set(official) - set(local)
            unexpected = set(local) - set(official)

            different = [
                day
                for day in set(official) & set(local)
                if official[day] != local[day]
            ]

            total_missing += len(missing)

            if series in core:

                core_discrepancies += (
                    len(missing)
                    + len(unexpected)
                    + len(different)
                )

            print(
                series,
                "official=", len(official),
                "local=", len(local),
                "recoverable=", len(missing),
                "unexpected=", len(unexpected),
                "different=", len(different),
                "source_nulls=", len(records) - len(official),
            )

            if different:

                print("Value differences:", [
                    (str(day), str(local[day]), str(official[day]))
                    for day in sorted(different)[:5]
                ])

assert core_discrepancies == 0

payload = json.dumps(
    evidence,
    default=str,
    sort_keys=True,
    separators=(",", ":"),
)

temporary = target.with_suffix(".tmp")
temporary.write_text(payload)
temporary.replace(target)

print("\n=== REPO SOURCE EVIDENCE ===")

print("Recoverable observations:", total_missing)
print("Core discrepancies:", core_discrepancies)
print("Evidence file:", target)
print("Evidence bytes:", target.stat().st_size)

print(
    "Evidence SHA256:",
    hashlib.sha256(target.read_bytes()).hexdigest(),
)

print("Original database writes: NONE")
print("Production changes: NONE")
