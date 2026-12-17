"""Targeted local repair of the April 9, 2020 FIMA vintage."""

import argparse
import hashlib
import json
import sqlite3

from pathlib import Path
from datetime import date, datetime, timezone
from decimal import Decimal
from unittest.mock import patch

from backend.metrics import global_dollar_funding as gd
from backend.scoring.factors import score_global_dollar_funding

parser = argparse.ArgumentParser()
parser.add_argument("--apply", action="store_true")
args = parser.parse_args()

DB = Path("data/liquidity.db").resolve(strict=True)

EVIDENCE = Path(
    "data/global_dollar_funding_evidence_20261217T212948Z.json"
)

assert hashlib.sha256(EVIDENCE.read_bytes()).hexdigest() == (
    "b21b3373590831371c1f8be30b68e4ee"
    "ed3df103fdc588b03078e71a78874074"
)

evidence = json.loads(EVIDENCE.read_bytes())

VINTAGE = "2020-04-09"
ASSESSMENT = date(2020, 4, 10)
SYMBOL = "fima_repo"

payload = evidence["vintages"][VINTAGE][SYMBOL]["payload"]

expected = {
    r["date"]: Decimal(r["value"]) / 1000
    for r in payload["observations"]
    if r["value"] != "."
}

assert expected
assert max(expected) == "2020-04-08"
assert expected["2020-04-08"] == Decimal("0.001")

assert all(
    d <= VINTAGE and v.is_finite() and v >= 0
    for d, v in expected.items()
)

mode = "rw" if args.apply else "ro"

conn = sqlite3.connect(
    DB.as_uri() + "?mode=" + mode,
    uri=True,
)

conn.execute("PRAGMA foreign_keys = ON")

indicator_id = conn.execute("""
    SELECT id FROM indicators WHERE symbol = ?
""", (SYMBOL,)).fetchone()[0]


def load(symbol, vintage):

    rows = conn.execute("""
        SELECT v.observation_date, v.value
        FROM observation_vintages v
        JOIN indicators i ON i.id = v.indicator_id
        WHERE i.symbol = ?
          AND v.vintage_date = ?
        ORDER BY v.observation_date
    """, (symbol, str(vintage))).fetchall()

    return [
        (date.fromisoformat(d), Decimal(str(v)))
        for d, v in rows
    ]


existing = {
    str(d): v
    for d, v in load(SYMBOL, VINTAGE)
}

for d in expected.keys() & existing.keys():

    assert expected[d] == existing[d], (
        f"Existing value conflicts with evidence: {d}"
    )

missing = {
    d: v for d, v in expected.items()
    if d not in existing
}

print("=== TARGETED FIMA VINTAGE REPAIR ===")
print("Database:", DB)
print("Vintage:", VINTAGE)
print("Assessment:", ASSESSMENT)
print("Archived numeric observations:", len(expected))
print("Existing observations:", len(existing))
print("Missing observations:", len(missing))

for d, v in sorted(missing.items()):
    print(d, v)


def verify(loader):

    with patch.object(
        gd, "_load_vintage_series",
        side_effect=loader,
    ):

        stats = gd.global_dollar_funding_statistics(
            as_of_date=ASSESSMENT
        )

    score = score_global_dollar_funding(
        float(stats.swap_usage_billions),
        float(stats.fima_repo_billions),
    )

    assert stats.swap_date == date(2020, 4, 8)
    assert stats.fima_date == date(2020, 4, 8)
    assert stats.swap_usage_billions == Decimal("358.077")
    assert stats.fima_repo_billions == Decimal("0.001")
    assert abs(score - 91.48562) < .000001

    print("Swap balance:", stats.swap_usage_billions)
    print("FIMA balance:", stats.fima_repo_billions)
    print("Recovered score:", score)
    print("Composite contribution:", score * .07)

    return score


if not args.apply:

    def projected_loader(symbol, vintage):

        if symbol == SYMBOL and str(vintage) == VINTAGE:

            combined = {**existing, **missing}

            return [
                (date.fromisoformat(d), v)
                for d, v in sorted(combined.items())
            ]

        return load(symbol, vintage)

    verify(projected_loader)

    print("Dry run successful.")
    print("Database writes: NONE")
    conn.close()
    raise SystemExit(0)


backup = None

if missing:

    stamp = datetime.now(timezone.utc).strftime(
        "%Y%m%dT%H%M%SZ"
    )

    backup = DB.parent / (
        f"liquidity_before_fima_repair_{stamp}.db"
    )

    with sqlite3.connect(backup) as destination:
        conn.backup(destination)

    print("Backup:", backup)

    now = datetime.now(timezone.utc).replace(
        tzinfo=None
    ).isoformat(sep=" ")

    try:

        conn.execute("BEGIN IMMEDIATE")

        for d, v in sorted(missing.items()):

            conn.execute("""
                INSERT INTO observation_vintages (
                    indicator_id,
                    observation_date,
                    vintage_date,
                    value,
                    retrieved_at,
                    created_at
                )
                VALUES (?, ?, ?, ?, ?, ?)
            """, (
                indicator_id,
                d,
                VINTAGE,
                str(v),
                now,
                now,
            ))

        score = verify(load)

        conn.commit()

    except Exception:

        conn.rollback()
        raise

else:

    score = verify(load)

conn.close()

report = {
    "assessment_date": str(ASSESSMENT),
    "vintage_date": VINTAGE,
    "symbol": SYMBOL,
    "verified": True,
    "inserted_observations": len(missing),
    "archived_numeric_observations": len(expected),
    "recovered_score": score,
    "composite_contribution": score * .07,
    "evidence": str(EVIDENCE),
    "backup": backup.name if backup else None,
    "scope": "local SQLite historical vintage only",
    "full_historical_snapshot_backfilled": False,
    "production_changed": False,
}

path = Path(
    "reports/global_dollar_funding_vintage_repair.json"
)

path.write_text(
    json.dumps(report, indent=2) + "\n"
)

print("Repair report:", path)
print("Local historical observations inserted:", len(missing))
print("Production changes: NONE")
