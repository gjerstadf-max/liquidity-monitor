"""Research-only Funding Conditions vintage pilot."""

import os
import sqlite3
import time
import statistics

from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from dotenv import dotenv_values


# Load only the FRED API key.

for path in [
    Path(".env"),
    Path("/Users/fgjerstad/liquidity-monitor/.env"),
]:
    if os.getenv("FRED_API_KEY"):
        break

    if path.is_file():
        key = dotenv_values(path).get("FRED_API_KEY")
        if key:
            os.environ["FRED_API_KEY"] = key

assert os.getenv("FRED_API_KEY"), "FRED key missing"

db = Path("data/liquidity.db").resolve()
assert db.is_file()

os.environ["INSTANCE_UNIX_SOCKET"] = ""
os.environ["DATABASE_URL"] = (
    "sqlite:///" + db.as_uri()
    + "?mode=ro&uri=true"
)

from backend.collectors.fred import (
    fetch_fred_series,
    fetch_fred_vintage_units,
)

from backend.services.fred_vintage_units import (
    resolve_vintage_transform,
)

from backend.scoring.factors import score_funding


ASSESSMENTS = [
    date(2019, 1, 11),
    date(2019, 9, 13),
    date(2019, 9, 17),
    date(2019, 9, 18),
    date(2020, 3, 13),
    date(2023, 3, 10),
    date(2023, 3, 13),
    date(2025, 11, 14),
]


# Read existing NY Fed observations.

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
            """, (symbol,))
        }

    local = {
        "SOFR": load_local("sofr"),
        "EFFR": load_local("effr"),
    }


def fetch_vintage(vintage):

    result = {}

    for symbol in ("SOFR", "EFFR"):

        units = fetch_fred_vintage_units(
            symbol, vintage
        )

        # Validate historical units before scoring.
        resolve_vintage_transform(units, "Percent")

        rows = fetch_fred_series(
            series_id=symbol,
            count=100,
            vintage_date=vintage,
        )

        result[symbol] = {
            row.observation_date: Decimal(str(row.value))
            for row in rows
            if row.observation_date <= vintage
        }

        print(
            symbol,
            "units=", units,
            "rows=", len(result[symbol]),
            "latest=", max(result[symbol]),
        )

        time.sleep(1.25)

    return result


def calculate(data, assessment, selected=None):

    if selected is None:

        selected = sorted(
            set(data["SOFR"]) & set(data["EFFR"]),
            reverse=True,
        )

        selected = [
            day for day in selected
            if day < assessment
        ][:60]

    if len(selected) != 60:
        raise RuntimeError(
            f"Expected 60 observations, got {len(selected)}"
        )

    spreads = [
        float(
            (data["SOFR"][day] - data["EFFR"][day])
            * 100
        )
        for day in selected
    ]

    avg = statistics.mean(spreads)
    std = statistics.pstdev(spreads)

    zscore = (
        (spreads[0] - avg) / std
        if std else 0.0
    )

    return {
        "anchor": selected[0],
        "dates": selected,
        "spread": spreads[0],
        "zscore": zscore,
        "score": score_funding(spreads[0], zscore),
        "window_days": (
            selected[0] - selected[-1]
        ).days,
    }


def display(label, result):

    print(
        f"{label}: "
        f"anchor={result['anchor']} "
        f"spread={result['spread']:.2f} "
        f"z={result['zscore']:.4f} "
        f"score={result['score']:.4f} "
        f"window={result['window_days']} days"
    )



if __name__ == "__main__":
    for assessment in ASSESSMENTS:

        previous = assessment - timedelta(days=1)

        print("\n" + "=" * 70)
        print("ASSESSMENT:", assessment)
        print("=" * 70)

        a = calculate(local, assessment)
        display("A Existing", a)

        try:

            print("\nPrior-day vintage:", previous)

            prior_data = fetch_vintage(previous)

            b = calculate(prior_data, assessment)
            display("B Conservative PIT", b)

            d = calculate(
                local,
                assessment,
                selected=b["dates"],
            )

            display("D Date-matched local", d)

            print(
                "Publication lag effect D-A:",
                round(d["score"] - a["score"], 6),
            )

            print(
                "Vintage effect B-D:",
                round(b["score"] - d["score"], 6),
            )

            for symbol in ("SOFR", "EFFR"):

                differences = [
                    (
                        day,
                        prior_data[symbol][day],
                        local[symbol][day],
                    )
                    for day in b["dates"]
                    if prior_data[symbol][day]
                    != local[symbol][day]
                ]

                print(
                    symbol,
                    "vintage value differences:",
                    len(differences),
                )

                for difference in differences[:5]:
                    print(" ", difference)

        except Exception as exc:

            print(
                "Prior-day comparison failed:",
                str(exc).replace(
                    os.environ["FRED_API_KEY"],
                    "[REDACTED]",
                )[:500],
            )

        try:

            print("\nAssessment-day vintage:", assessment)

            same_day_data = fetch_vintage(assessment)

            c = calculate(same_day_data, assessment)

            display("C End-of-day vintage", c)

            print(
                "Assessment-day vintage vs A:",
                round(c["score"] - a["score"], 6),
            )

        except Exception as exc:

            print(
                "Assessment-day comparison failed:",
                str(exc).replace(
                    os.environ["FRED_API_KEY"],
                    "[REDACTED]",
                )[:500],
            )


    print("\nDatabase writes: NONE")
    print("Production changes: NONE")
