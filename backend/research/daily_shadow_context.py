"""Daily and weekly evidence alignment for shadow assessments."""

import csv
import hashlib
import json

from datetime import date, timedelta
from pathlib import Path

from backend.services.freshness import is_fed_business_day

from backend.services.shadow_assessment_store import (
    previous_runs,
)

from backend.research.historical_analogue_shadow import (
    historical_week,
    bridge_week,
    retrieve,
)

from backend.research.liquidity_evidence_shadow import (
    build_evidence,
)

REPORTS = Path("reports")


def weekly_anchor(day):

    friday = day + timedelta(days=4 - day.weekday())

    while not is_fed_business_day(friday):

        friday -= timedelta(days=1)

    return friday


def is_weekly_assessment(day):

    return (
        is_fed_business_day(day)
        and day == weekly_anchor(day)
    )


def sha(path):

    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_bootstrap():

    manifest = json.loads(
        Path("research_assets/manifest.json").read_text()
    )

    for filename, expected in manifest.items():

        path = Path(filename)

        if sha(path) != expected["sha256"]:
            raise RuntimeError(
                f"Operational evidence fingerprint mismatch: {filename}"
            )

    source = REPORTS / (
        "historical_liquidity_ai_replay_inputs.jsonl"
    )

    expected = (
        "4231758143b86f551a0c7c44326a2c3be"
        "0aa79163beaae4dc6773b52bffeda3a"
    )

    if sha(source) != expected:

        raise RuntimeError(
            "Frozen AI research fingerprint mismatch"
        )

    frozen = json.loads(
        source.read_text().splitlines()[-1]
    )

    bridge_path = Path(
        "research_assets/weekly_bridge.json"
    )

    bridge = json.loads(
        bridge_path.read_text()
    )["assessments"]

    expected_dates = [
        "2026-11-20",
        "2026-11-27",
        "2026-12-04",
        "2026-12-11",
        "2026-12-18",
    ]

    assert [
        r["assessment_date"] for r in bridge
    ] == expected_dates

    return frozen, bridge


def select_prior_assessments(bridge, stored, version, day):
    """
    Preserve the first complete run for each prior date.

    If no complete run exists, retain an incomplete assessment
    so that missing weekly evidence remains visible.
    """

    selected = {}

    for assessment in bridge:

        d = assessment["assessment_date"]

        if d < day and assessment["version"] == version:

            selected[d] = assessment

    for row in stored:

        if not row["complete"]:
            continue

        assessment = row["payload"]["assessment"]

        d = assessment["assessment_date"]

        if d >= day or assessment["version"] != version:
            continue

        if d not in selected:

            selected[d] = assessment

        elif (
            not selected[d]["complete"]
            and row["complete"]
        ):

            selected[d] = assessment

    return selected


def unavailable_retrieval(assessment):

    day = assessment["assessment_date"]

    scores = {
        f: item["score"]
        for f, item in assessment["factors"].items()
    }

    return {
        "status": "query_quality_insufficient",
        "candidate_count": 0,
        "analogues": [],
        "query": {
            "assessment_date": day,
            "feature_start": str(
                date.fromisoformat(day) - timedelta(weeks=4)
            ),
            "levels": scores,
            "changes_4w": {
                f: None for f in scores
            },
            "full_trajectory_window_usable": False,
            "quality_problems": [
                {
                    "date": day,
                    "reason": "non_weekly_assessment",
                }
            ],
        },
    }


def weekly_retrieval(assessment, prior):

    panel_path = REPORTS / (
        "integrated_weekly_research_panel.csv"
    )

    assert sha(panel_path) == (
        "aab03e8063fedc728e0c510a66e312701"
        "3205c758a55904ad839784845f131f5"
    )

    with panel_path.open() as f:

        historical = [
            historical_week(row)
            for row in csv.DictReader(f)
        ]

    with (
        REPORTS / "funding_repo_daily_research.csv"
    ).open() as f:

        daily = list(csv.DictReader(f))

    day = date.fromisoformat(
        assessment["assessment_date"]
    )

    bridge = [
        bridge_week(item)
        for d, item in sorted(prior.items())
        if (
            d > "2026-11-13"
            and is_weekly_assessment(date.fromisoformat(d))
        )
    ]

    bridge.append(bridge_week(assessment))

    return retrieve(
        historical,
        daily,
        day,
        bridge_rows=bridge,
    )


def build_daily_context(engine, assessment):

    day = assessment["assessment_date"]
    version = assessment["version"]
    assessment_date = date.fromisoformat(day)

    frozen, bridge = load_bootstrap()

    stored = previous_runs(
        engine, day, version
    )

    prior = select_prior_assessments(
        bridge, stored, version, day
    )

    weekly = is_weekly_assessment(assessment_date)

    if weekly:

        retrieval = weekly_retrieval(
            assessment, prior
        )

    else:

        retrieval = unavailable_retrieval(
            assessment
        )

    constraints = list(
        frozen["interpretation_constraints"]
    )

    if not weekly:

        constraints.extend([
            "This is a non-weekly assessment.",
            "Historical matching is withheld to preserve weekly alignment.",
        ])

    constraints.extend([
        "Distinguish localized deterioration from systemwide vulnerability.",
        "A relative increase from a low absolute spread is not necessarily material.",
        "Commercial paper credit-tier spreads are A2/P2 minus AA.",
        "Do not infer stress from unavailable historical comparisons.",
    ])

    context = build_evidence(
        assessment, retrieval, constraints
    )

    complete_dates = [
        d for d, item in prior.items()
        if item["complete"]
    ]

    if complete_dates:

        previous_date = max(complete_dates)
        previous = prior[previous_date]

        for f, item in assessment["factors"].items():

            old_score = previous["factors"][f]["score"]

            context["economic_evidence"][f][
                "previous_assessment_comparison"
            ] = {
                "date": previous_date,
                "score": old_score,
                "score_change": item["score"] - old_score,
            }

    return context
