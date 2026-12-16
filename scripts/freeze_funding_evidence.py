"""Persist and validate Funding Conditions vintage evidence."""

import csv
import json
import sqlite3
import hashlib
import math

from pathlib import Path
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from scripts.pilot_funding_vintages import (
    fetch_vintage,
    calculate,
    local,
)

report = Path(
    "reports/funding_publication_adjusted_monthly.csv"
)

db = Path(
    "data/funding_vintage_evidence_20261216.db"
).resolve()

assert report.is_file()

original = Path("data/liquidity.db").resolve()

assert db != original

if db.exists():
    assert not db.samefile(original)

with report.open(newline="") as f:
    assessments = list(csv.DictReader(f))

assert len(assessments) == 95
assert len({
    r["evaluation_date"] for r in assessments
}) == 95


def encode(data):

    return json.dumps(
        {
            symbol: {
                str(day): str(value)
                for day, value in values.items()
            }
            for symbol, values in data.items()
        },
        sort_keys=True,
        separators=(",", ":"),
    )


def decode(payload):

    return {
        symbol: {
            date.fromisoformat(day): Decimal(value)
            for day, value in values.items()
        }
        for symbol, values in json.loads(payload).items()
    }


def digest(payload):

    return hashlib.sha256(
        payload.encode()
    ).hexdigest()


def now():

    return datetime.now(timezone.utc).isoformat()


def verify_score(metrics, row, label):

    assert str(metrics["anchor"]) == row[f"{label}_anchor"]

    assert len(metrics["dates"]) == 60

    assert math.isclose(
        metrics["score"],
        float(row[f"{label}_score"]),
        rel_tol=0,
        abs_tol=1e-9,
    ), (
        row["evaluation_date"],
        label,
        metrics["score"],
        row[f"{label}_score"],
    )


conn = sqlite3.connect(db)

with conn:

    conn.execute("""
        CREATE TABLE IF NOT EXISTS snapshots (
            snapshot_key TEXT PRIMARY KEY,
            captured_at TEXT NOT NULL,
            payload TEXT NOT NULL,
            sha256 TEXT NOT NULL
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS metadata (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        )
    """)

    metadata = {
        "report_sha256": hashlib.sha256(
            report.read_bytes()
        ).hexdigest(),
        "archive_source": "ALFRED SOFR and EFFR",
        "local_source": "NY Fed historical reference rates",
        "units": "Percent",
        "research_only": "true",
        "intraday_vintage_verified": "false",
    }

    for key, value in metadata.items():

        conn.execute("""
            INSERT OR IGNORE INTO metadata
            VALUES (?, ?)
        """, (key, value))

        stored = conn.execute("""
            SELECT value FROM metadata WHERE key = ?
        """, (key,)).fetchone()[0]

        assert stored == value, (
            f"Existing evidence metadata differs: {key}"
        )


def save_snapshot(key, data):

    payload = encode(data)

    with conn:

        conn.execute("""
            INSERT INTO snapshots
            VALUES (?, ?, ?, ?)
        """, (
            key,
            now(),
            payload,
            digest(payload),
        ))


def load_snapshot(key):

    row = conn.execute("""
        SELECT payload, sha256
        FROM snapshots
        WHERE snapshot_key = ?
    """, (key,)).fetchone()

    if row is None:
        return None

    payload, checksum = row

    assert digest(payload) == checksum

    return decode(payload)


# Preserve the complete local historical rates.

stored_local = load_snapshot("NYFED_LOCAL")

if stored_local is None:
    save_snapshot("NYFED_LOCAL", local)
else:
    assert stored_local == local, (
        "Local historical observations have changed"
    )


# Retrieve and validate archived vintages.

verified = 0
archive_unavailable = 0

for number, row in enumerate(assessments, start=1):

    assessment = date.fromisoformat(
        row["evaluation_date"]
    )

    print(
        f"\n[{number}/95] {assessment}",
        flush=True,
    )

    verify_score(
        calculate(local, assessment),
        row,
        "A",
    )

    if row["status"] == "archive_unavailable":

        archive_unavailable += 1
        print("Expected archive limitation")
        continue

    assert row["status"] == "all_four_available"

    for label, vintage in [
        ("B", assessment - timedelta(days=1)),
        ("C", assessment),
    ]:

        key = vintage.isoformat()

        data = load_snapshot(key)

        reused = data is not None

        if data is None:
            data = fetch_vintage(vintage)

        metrics = calculate(data, assessment)

        verify_score(metrics, row, label)

        if not reused:
            save_snapshot(key, data)

        verified += 1

        print(
            label,
            vintage,
            "verified",
            "reused" if reused else "stored",
            flush=True,
        )


print("\n=== FUNDING EVIDENCE SUMMARY ===")

print("Assessments:", len(assessments))
print("Verified vintage calculations:", verified)
print("Archive limitations:", archive_unavailable)

count = conn.execute("""
    SELECT COUNT(*) FROM snapshots
""").fetchone()[0]

print("Stored snapshots:", count)

integrity = conn.execute(
    "PRAGMA quick_check"
).fetchone()[0]

print("Database integrity:", integrity)

assert verified == 184
assert archive_unavailable == 3
assert count == 185
assert integrity == "ok"

conn.close()

print(
    "Database SHA256:",
    hashlib.sha256(db.read_bytes()).hexdigest(),
)

print("Evidence database:", db)
print("Original database writes: NONE")
print("Production changes: NONE")
