"""Integrated quantitative evidence for the V2.1 AI interpreter."""

from calendar import monthrange
from copy import deepcopy
from datetime import date
from statistics import median
from math import fsum

from backend.scoring.integrated_shadow import (
    SHADOW_FACTOR_WEIGHTS,
)

from backend.research.historical_analogue_shadow import (
    FACTORS,
    HORIZONS,
    CLOSE_LIMIT,
    ACCEPTANCE_LIMIT,
)

VERSION = "liquidity-evidence-shadow-v1"

MIN_SUMMARY_MATCHES = 3


def vulnerability_diagnostics(scores, changes, internal_repo):

    system = scores["system_liquidity"]
    change = changes["system_liquidity"]

    if system is None or change is None:

        vulnerability = "not_evaluable"

    else:

        vulnerability = (
            "present"
            if system >= 40 and change >= 20
            else "absent"
        )

    if system is None or internal_repo is None:

        convergence = "not_evaluable"

    else:

        convergence = (
            "present"
            if system >= 50 and internal_repo >= 40
            else "absent"
        )

    return {
        "system_liquidity_elevated_and_rising":
            vulnerability,

        "system_liquidity_repo_convergence":
            convergence,

        "research_only": True,
        "validated_warning_rule": False,
    }


def calendar_label(value):

    day = date.fromisoformat(value)

    remaining = (
        monthrange(day.year, day.month)[1] - day.day
    )

    if remaining <= 3:
        if day.month == 12:
            return "year_end"
        if day.month in (3, 6, 9):
            return "quarter_end"
        return "month_end"

    if day.day <= 3:
        return "month_start"

    return "other"


def historical_context(retrieval):

    query = retrieval["query"]

    analogues = deepcopy(retrieval["analogues"])

    for analogue in analogues:

        assert analogue["distance"] <= ACCEPTANCE_LIMIT

        assert (
            analogue["outcome_end"]
            < query["feature_start"]
        )

        analogue["similarity"] = (
            "close"
            if analogue["distance"] <= CLOSE_LIMIT
            else "moderate"
        )

        analogue["trajectory_distance"] = (
            analogue["change_distance"]
        )

        analogue["calendar_context"] = {
            "query": calendar_label(
                query["assessment_date"]
            ),
            "analogue": calendar_label(
                analogue["analogue_date"]
            ),
        }

        level_gaps = {
            f: abs(
                query["levels"][f]
                - analogue["factor_scores"][f]
            )
            for f in FACTORS
        }

        trajectory_gaps = {
            f: abs(
                query["changes_4w"][f]
                - analogue["factor_changes_4w"][f]
            )
            for f in FACTORS
        }

        analogue["factor_level_gaps"] = level_gaps

        analogue["factor_trajectory_gaps"] = (
            trajectory_gaps
        )

        largest = max(level_gaps, key=level_gaps.get)

        analogue["largest_level_difference"] = {
            "factor": largest,
            "absolute_gap": level_gaps[largest],
        }

        largest = max(
            trajectory_gaps,
            key=trajectory_gaps.get,
        )

        analogue["largest_trajectory_difference"] = {
            "factor": largest,
            "absolute_gap": trajectory_gaps[largest],
        }

    ordered = sorted(
        analogues,
        key=lambda a: a["feature_start"],
    )

    for previous, current in zip(
        ordered, ordered[1:]
    ):

        assert (
            previous["outcome_end"]
            < current["feature_start"]
        )

    n = len(analogues)

    close = sum(
        a["similarity"] == "close"
        for a in analogues
    )

    status = retrieval["status"]

    if status not in {
        "insufficient_history",
        "query_quality_insufficient",
    }:

        if n == 0:
            status = "no_acceptable_analogues"

        elif n < MIN_SUMMARY_MATCHES:
            status = "limited_historical_context"

        elif close >= MIN_SUMMARY_MATCHES:
            status = "close_historical_context"

        else:
            status = "moderate_historical_context"

    summary = None

    if n >= MIN_SUMMARY_MATCHES:

        summary = {}

        for h in HORIZONS:

            history = [
                a["subsequent_outcomes"][str(h)]
                for a in analogues
            ]

            peaks = [
                a["peak_spread_bp"]
                for a in history
            ]

            summary[str(h)] = {
                "historical_windows": n,

                "persistent_pressure_count": sum(
                    a["persistent_10bp"]
                    for a in history
                ),

                "acute_pressure_count": sum(
                    a["acute_25bp"]
                    for a in history
                ),

                "minimum_peak_spread_bp": min(peaks),

                "median_peak_spread_bp": median(peaks),

                "maximum_peak_spread_bp": max(peaks),
            }

    return {
        "status": status,
        "candidate_count": retrieval["candidate_count"],
        "nearest_distance": retrieval.get("nearest_distance"),
        "accepted_analogues": n,
        "close_analogues": close,
        "analogues": analogues,
        "historical_outcome_summary": summary,
    }


def build_evidence(
    integrated,
    retrieval,
    interpretation_constraints,
):

    assessment = integrated["assessment_date"]
    query = retrieval["query"]

    assert query["assessment_date"] == assessment

    factors = integrated["factors"]

    scores = {
        f: factors[f]["score"]
        for f in FACTORS
    }

    assert scores == query["levels"]

    trajectory_usable = (
        query["full_trajectory_window_usable"]
    )

    changes = {
        f: (
            query["changes_4w"][f]
            if trajectory_usable
            else None
        )
        for f in FACTORS
    }

    contributions = {
        f: factors[f]["contribution"]
        for f in FACTORS
    }

    if integrated["complete"]:

        assert abs(
            fsum(contributions.values())
            - integrated["score"]
        ) < 1e-10

    system = factors["system_liquidity"]

    cp = factors["commercial_paper"]

    cp_usable = (
        cp["available"] is True
        and cp.get("exact_vintage_verified") is True
        and cp.get(
            "candidate_freshness_usable", True
        ) is True
    )

    economic_evidence = {}

    for f in FACTORS:

        economic_evidence[f] = {
            k: deepcopy(v)
            for k, v in factors[f].items()
            if k not in {
                "weight",
                "contribution",
                "score",
            }
        }

    # Use the actual calculated buffer, not the legacy
    # reserves + RRP - TGA definition.

    buffer = system.get("buffer", {}).get(
        "current_billions"
    )

    internal_repo = factors[
        "repo_market_pressure"
    ].get("internal_only_score")

    return {
        "version": VERSION,
        "assessment_date": assessment,
        "research_only": True,

        "current_assessment": {
            "composite": integrated["score"],
            "factor_scores": scores,
            "factor_changes_4w": changes,

            "liquidity_buffer_billions": buffer,

            "current_scores_complete":
                integrated["complete"],

            "current_CP_candidate_freshness_usable":
                cp_usable,

            "full_trajectory_window_usable":
                trajectory_usable,
        },

        "historical_context":
            historical_context(retrieval),

        "composite_weights":
            dict(SHADOW_FACTOR_WEIGHTS),

        "composite_contributions":
            contributions,

        "economic_evidence":
            economic_evidence,

        "vulnerability_diagnostics":
            vulnerability_diagnostics(
                scores,
                changes,
                internal_repo,
            ),

        "limitations": {
            "calibrated_forecast": False,
            "prospective_validation": False,
            "acute_prediction_supported": False,
            "peak_spread_prediction_supported": False,
            "monetary_policy_regime_compared": False,
            "full_intraday_PIT_verified": False,
            "similarity_thresholds_calibrated": False,
        },

        "evidence_limitations": {
            "policy_regime_comparison_available": False,
            "all_factor_vintages_verified": False,
            "historical_context_is_not_forecast": True,

            "trajectory_quality_problems":
                query["quality_problems"],

            "assessment_is_reconstructed": True,

            "factor_diagnostic_schema":
                "integrated_shadow_native",
        },

        # Retain the historical-replay safeguards because
        # this assessment reconstructs the morning cutoff.

        "replay_metadata": {
            "historical_replay": True,
            "full_sample_performance_removed": True,
            "retrospectively_designed_methodology": True,
            "prospective_validation": False,
            "external_historical_knowledge_permitted": False,
        },

        "interpretation_constraints": list(
            interpretation_constraints
        ),
    }
