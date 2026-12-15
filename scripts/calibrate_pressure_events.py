import csv
import json
import re
from datetime import date
from pathlib import Path

from backend.metrics.commercial_paper import get_session
from backend.metrics.system_liquidity import (
    build_system_liquidity_history,
)
from backend.scoring import service
from backend.scoring.factors import score_system_liquidity


EVENTS = [
    ("2019_repo", date(2019, 9, 18)),
    ("2020_initial", date(2020, 3, 17)),
    ("2020_broad", date(2020, 3, 27)),
    ("2020_dollar", date(2020, 4, 3)),
    ("2023_banks", date(2023, 3, 17)),
    ("2023_fima", date(2023, 3, 27)),
    ("2026_month_end", date(2026, 12, 1)),
]

WEIGHTS = {
    "Funding Conditions": 0.20,
    "System Liquidity": 0.15,
    "Repo Market Pressure": 0.15,
    "Treasury Intermediation": 0.15,
    "Treasury Market Activity": 0.10,
    "Commercial Paper": 0.08,
    "Bank Funding": 0.10,
    "Global Dollar Funding": 0.07,
}


def slug(name):
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


def reserve_only_score(as_of):
    history = build_system_liquidity_history(
        lookback=52,
        as_of_date=as_of,
    )

    values = [
        float(point.reserve_balances_billions)
        for point in history
    ]

    if len(values) < 14:
        raise RuntimeError("Insufficient reserve observations")

    current = values[0]

    percentile = (
        sum(value <= current for value in values)
        / len(values)
        * 100
    )

    four_week_change = current - values[4]
    thirteen_week_change = current - values[13]

    return float(score_system_liquidity(
        percentile,
        four_week_change,
        thirteen_week_change,
    ))


def run_case(event, as_of, scenario, cp_limit=None):
    row = {
        "event": event,
        "evaluation_date": as_of.isoformat(),
        "scenario": scenario,
        "replay_status": "provisional",
        "error": "",
    }

    original_cp_limit = service.MAX_SOURCE_AGE_DAYS[
        "Commercial Paper"
    ]

    try:
        if cp_limit is not None:
            service.MAX_SOURCE_AGE_DAYS[
                "Commercial Paper"
            ] = cp_limit

        report = service.calculate_pressure_score(
            as_of_date=as_of,
            strict=False,
        )

    except Exception as exc:
        row["error"] = f"{type(exc).__name__}: {exc}"
        return row

    finally:
        service.MAX_SOURCE_AGE_DAYS[
            "Commercial Paper"
        ] = original_cp_limit

    row["composite_existing"] = report.composite.value
    row["coverage"] = report.composite.coverage

    valid = [
        obs for obs in report.observations
        if obs.score is not None
    ]

    row["max_factor_score"] = (
        max(float(obs.score) for obs in valid)
        if valid else None
    )

    row["factor_count_ge_50"] = sum(
        float(obs.score) >= 50
        for obs in valid
    )

    row["weighted_breadth_ge_50"] = sum(
        WEIGHTS.get(obs.name, 0)
        for obs in valid
        if float(obs.score) >= 50
    )

    for obs, contribution in zip(
        report.observations,
        report.composite.factors,
    ):
        prefix = slug(obs.name)

        row[f"{prefix}_score"] = obs.score
        row[f"{prefix}_points"] = contribution.points

        row[f"{prefix}_observation_date"] = (
            str(obs.observation_date)
            if obs.observation_date else ""
        )

        row[f"{prefix}_source_dates"] = json.dumps({
            key: str(value)
            for key, value in obs.source_dates.items()
        })

        row[f"{prefix}_error"] = obs.error or ""

    system_observation = next(
        (
            obs for obs in report.observations
            if obs.name == "System Liquidity"
        ),
        None,
    )

    try:
        alternative = reserve_only_score(as_of)
        row["system_reserves_only_score"] = alternative

        if (
            report.composite.value is not None
            and system_observation is not None
            and system_observation.score is not None
        ):
            row["composite_reserves_only"] = (
                float(report.composite.value)
                + WEIGHTS["System Liquidity"]
                * (
                    alternative
                    - float(system_observation.score)
                )
            )
        else:
            row["composite_reserves_only"] = None

    except Exception as exc:
        row["reserve_only_error"] = (
            f"{type(exc).__name__}: {exc}"
        )

    return row


def main():
    db_path = Path("data/liquidity.db").resolve()

    with get_session() as session:
        url = session.get_bind().url

        if (
            url.get_backend_name() != "sqlite"
            or Path(url.database).resolve() != db_path
        ):
            raise SystemExit(
                "Refusing to run outside local SQLite database"
            )

    rows = []

    for event, as_of in EVENTS:
        print(f"Calculating {event}: {as_of}")

        rows.append(run_case(
            event,
            as_of,
            "standard",
        ))

        # Explicit sensitivity only; never silently override.
        if event == "2026_month_end":
            rows.append(run_case(
                event,
                as_of,
                "cp_holiday_7d",
                cp_limit=7,
            ))

    preferred_columns = [
        "event",
        "evaluation_date",
        "scenario",
        "replay_status",
        "composite_existing",
        "composite_reserves_only",
        "system_reserves_only_score",
        "coverage",
        "max_factor_score",
        "factor_count_ge_50",
        "weighted_breadth_ge_50",
        "error",
    ]

    extra_columns = sorted(
        set().union(*(row.keys() for row in rows))
        - set(preferred_columns)
    )

    output = Path("reports/pressure_event_calibration.csv")

    with output.open("w", newline="") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=preferred_columns + extra_columns,
        )
        writer.writeheader()
        writer.writerows(rows)

    print("\n" + "=" * 115)
    print(
        f"{'Event':22} {'Scenario':16}"
        f" {'Existing':>10} {'Reserve-only':>13}"
        f" {'Coverage':>10} {'>=50':>6}"
        f" {'Breadth':>9}"
    )
    print("-" * 115)

    for row in rows:
        def fmt(value):
            return (
                f"{float(value):.2f}"
                if value is not None else "MISSING"
            )

        print(
            f"{row['event']:22} "
            f"{row['scenario']:16} "
            f"{fmt(row.get('composite_existing')):>10} "
            f"{fmt(row.get('composite_reserves_only')):>13} "
            f"{fmt(row.get('coverage')):>10} "
            f"{str(row.get('factor_count_ge_50', '')):>6} "
            f"{fmt(row.get('weighted_breadth_ge_50')):>9}"
        )

        if row.get("error"):
            print("  ERROR:", row["error"])

    print("\nSaved:", output)


if __name__ == "__main__":
    main()
