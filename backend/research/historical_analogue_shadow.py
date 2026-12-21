"""Historical analogue retrieval using frozen research methodology."""

from bisect import bisect_right
from datetime import date, timedelta
from math import sqrt, fsum, isfinite

from backend.scoring.integrated_shadow import (
    SHADOW_FACTOR_WEIGHTS,
)

VERSION = "historical-analogue-shadow-v1"

FACTORS = tuple(SHADOW_FACTOR_WEIGHTS)

HORIZONS = (5, 10, 20, 60)

TOP_K = 5
MIN_CANDIDATES = 20
CLOSE_LIMIT = .10
ACCEPTANCE_LIMIT = .15


def day(value):
    return date.fromisoformat(str(value)[:10])


def numeric(value):

    try:
        value = float(value)
    except (TypeError, ValueError):
        return None

    return value if isfinite(value) else None


def truth(value):
    return value is True or str(value).lower() == "true"


def historical_week(row):

    return {
        "assessment_date": day(row["evaluation_date"]),
        "scores": {
            f: numeric(row.get(f"{f}_score"))
            for f in FACTORS
        },
        "cp_usable": truth(
            row["commercial_paper__candidate_freshness_usable"]
        ),
        "composite": numeric(
            row.get("research_composite_D")
        ),
        "liquidity_buffer_billions": numeric(
            row.get("system_liquidity__D_proxy")
        ),
    }


def bridge_week(result):

    cp = result["factors"]["commercial_paper"]

    return {
        "assessment_date": day(result["assessment_date"]),
        "scores": {
            f: (
                numeric(result["factors"][f]["score"])
                if result["factors"][f]["available"]
                else None
            )
            for f in FACTORS
        },
        "cp_usable": (
            cp["available"] is True
            and cp.get("exact_vintage_verified") is True
            and cp.get(
                "candidate_freshness_usable", True
            ) is True
        ),
        "composite": numeric(result["score"]),
    }


def valid_score(value):

    return (
        value is not None
        and isfinite(value)
        and 0 <= value <= 100
    )


def index_weeks(rows):

    indexed = {}

    for row in rows:

        d = row["assessment_date"]

        if d in indexed:
            raise ValueError(f"Duplicate assessment: {d}")

        indexed[d] = row

    return indexed


def trajectory(indexed, assessment):

    # Weekly assessments can move to another weekday
    # because of holidays. Preserve the actual dates
    # while requiring five consecutive calendar weeks.

    monday = assessment - timedelta(
        days=assessment.weekday()
    )

    dates = []

    for i in range(4, 0, -1):

        week_start = monday - timedelta(weeks=i)

        candidates = [
            week_start + timedelta(days=j)
            for j in range(7)
            if week_start + timedelta(days=j) in indexed
        ]

        if len(candidates) > 1:
            raise ValueError(
                f"Multiple assessments in week {week_start}"
            )

        if candidates:
            dates.append(candidates[0])
        else:
            # Retain the missing week so the existing
            # quality safeguard rejects the trajectory.
            dates.append(
                assessment - timedelta(weeks=i)
            )

    # Never substitute a later observation for the
    # actual assessment date.
    dates.append(assessment)

    problems = []

    for d in dates:

        row = indexed.get(d)

        if row is None:
            problems.append({
                "date": str(d),
                "reason": "assessment_missing",
            })
            continue

        missing = [
            f for f in FACTORS
            if not valid_score(row["scores"].get(f))
        ]

        if missing:
            problems.append({
                "date": str(d),
                "reason": "incomplete_scores",
                "missing_factors": missing,
            })

        if not row["cp_usable"]:
            problems.append({
                "date": str(d),
                "reason": "commercial_paper_unusable",
            })

    first = indexed.get(dates[0], {}).get("scores", {})
    last = indexed.get(dates[-1], {}).get("scores", {})

    changes = {
        f: (
            last[f] - first[f]
            if valid_score(first.get(f))
            and valid_score(last.get(f))
            else None
        )
        for f in FACTORS
    }

    return {
        "assessment_date": str(assessment),
        "feature_start": str(dates[0]),
        "weekly_dates": [str(d) for d in dates],
        "levels": last,
        "changes_4w": changes,
        "full_trajectory_window_usable": not problems,
        "quality_problems": problems,
    }


def distance(query, candidate):

    level = sqrt(fsum(
        ((query["levels"][f] - candidate["levels"][f])
         / 100) ** 2
        for f in FACTORS
    ) / len(FACTORS))

    change = sqrt(fsum(
        ((query["changes_4w"][f]
          - candidate["changes_4w"][f]) / 100) ** 2
        for f in FACTORS
    ) / len(FACTORS))

    return .70 * level + .30 * change, level, change


def outcome_history(daily_rows):

    seen = set()
    observations = []

    for row in sorted(
        daily_rows,
        key=lambda r: day(r["evaluation_date"]),
    ):

        anchor = day(row["funding_anchor"])

        if anchor in seen:
            continue

        seen.add(anchor)

        spread = numeric(row["funding_spread_bp"])

        if spread is None:
            raise ValueError("Invalid funding outcome observation")

        observations.append((
            day(row["evaluation_date"]), spread
        ))

    return observations


def subsequent_outcomes(observations, dates, assessment):

    start = bisect_right(dates, assessment)

    future = observations[start:start + 60]

    if len(future) < 60:
        return None

    result = {}

    for h in HORIZONS:

        window = future[:h]

        spreads = [v for _, v in window]

        result[str(h)] = {
            "end": str(window[-1][0]),
            "peak_spread_bp": max(spreads),
            "persistent_10bp": any(
                a >= 10 and b >= 10
                for a, b in zip(spreads, spreads[1:])
            ),
            "acute_25bp": any(v >= 25 for v in spreads),
        }

    return result


def retrieve(
    historical_rows,
    daily_rows,
    assessment,
    bridge_rows=(),
):

    historical = index_weeks(historical_rows)

    combined = index_weeks(
        list(historical_rows) + list(bridge_rows)
    )

    query = trajectory(combined, assessment)

    result = {
        "version": VERSION,
        "query": query,
        "candidate_count": 0,
        "selected": [],
        "analogues": [],
        "accepted_analogues": 0,
        "close_analogues": 0,
        "historical_outcome_summary": None,
        "research_only": True,
        "predictive_probability_calibrated": False,
    }

    if not query["full_trajectory_window_usable"]:

        result["status"] = "query_quality_insufficient"

        return result

    observations = outcome_history(daily_rows)

    dates = [d for d, _ in observations]

    query_start = day(query["feature_start"])

    candidates = []

    for d in sorted(historical):

        if d >= query_start:
            continue

        candidate = trajectory(historical, d)

        if not candidate["full_trajectory_window_usable"]:
            continue

        outcomes = subsequent_outcomes(
            observations, dates, d
        )

        if outcomes is None:
            continue

        outcome_end = day(outcomes["60"]["end"])

        if outcome_end >= query_start:
            continue

        total, level, change = distance(query, candidate)

        candidates.append({
            "analogue_date": str(d),
            "feature_start": candidate["feature_start"],
            "outcome_end": str(outcome_end),
            "distance": total,
            "level_distance": level,
            "change_distance": change,
            "factor_scores": candidate["levels"],
            "liquidity_buffer_billions": historical[d].get(
                "liquidity_buffer_billions"
            ),
            "factor_changes_4w": candidate["changes_4w"],
            "subsequent_outcomes": outcomes,
        })

    result["candidate_count"] = len(candidates)

    if len(candidates) < MIN_CANDIDATES:

        result["status"] = "insufficient_history"

        return result

    selected = []

    for candidate in sorted(
        candidates,
        key=lambda r: r["distance"],
    ):

        if any(
            candidate["feature_start"] <= other["outcome_end"]
            and other["feature_start"] <= candidate["outcome_end"]
            for other in selected
        ):
            continue

        selected.append(candidate)

        if len(selected) == TOP_K:
            break

    accepted = [
        r for r in selected
        if r["distance"] <= ACCEPTANCE_LIMIT
    ]

    result.update({
        "status": (
            "complete_retrieval"
            if len(selected) == TOP_K
            else "limited_nonoverlapping_history"
        ),
        "nearest_distance": min(
            r["distance"] for r in candidates
        ),
        "selected": selected,
        "analogues": accepted,
        "accepted_analogues": len(accepted),
        "close_analogues": sum(
            r["distance"] <= CLOSE_LIMIT
            for r in accepted
        ),
    })

    return result
