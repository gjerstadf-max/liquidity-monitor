from fastapi import APIRouter, Query

from backend.services.daily_snapshot import (
    build_daily_snapshot,
)
from backend.services.funding_history import (
    get_funding_history,
)
from backend.services.refresh_run_store import (
    get_production_refresh_health,
)

router = APIRouter(
    prefix="/api",
    tags=["Liquidity Monitor"],
)

def _assessment_factors(
    assessment,
) -> dict[str, dict[str, str]]:
    """
    Serialize all registered factor assessments.

    Factor keys come from the assessment registry.
    Individual factor economics remain outside the API.
    """

    return {
        factor.key: {
            "verdict":
                factor.assessment.verdict,

            "confidence":
                factor.assessment.confidence,

            "summary":
                factor.assessment.summary,
        }

        for factor
        in assessment.factors
    }


# =============================================================
# DAILY SNAPSHOT
# =============================================================


@router.get("/snapshot")
def get_snapshot():

    snapshot = build_daily_snapshot(
        include_news=True
    )

    return {
        # -----------------------------------------------------
        # GENERATED
        # -----------------------------------------------------

        "generated_at":
            snapshot.generated_at.isoformat(),

        # -----------------------------------------------------
        # QUALITATIVE ASSESSMENT
        # -----------------------------------------------------

        "assessment": {
          "overall_verdict":
            snapshot.assessment.overall_verdict,

        "confidence":
            snapshot.assessment.confidence,

        "summary":
            snapshot.assessment.summary,

        **_assessment_factors(
            snapshot.assessment
        ),
    },

        # -----------------------------------------------------
        # FUNDING SNAPSHOT
        # -----------------------------------------------------

        "funding": {
            "observation_date":
                snapshot.funding
                .observation_date
                .isoformat(),

            "previous_observation_date":
                snapshot.funding
                .previous_observation_date
                .isoformat(),

            "sofr":
                float(
                    snapshot.funding.sofr
                ),

            "previous_sofr":
                float(
                    snapshot.funding.previous_sofr
                ),

            "sofr_change_bp":
                float(
                    snapshot.funding.sofr_change_bp
                ),

            "effr":
                float(
                    snapshot.funding.effr
                ),

            "previous_effr":
                float(
                    snapshot.funding.previous_effr
                ),

            "effr_change_bp":
                float(
                    snapshot.funding.effr_change_bp
                ),

            "spread_basis_points":
                float(
                    snapshot.funding
                    .spread_basis_points
                ),

            "previous_spread_basis_points":
                float(
                    snapshot.funding
                    .previous_spread_basis_points
                ),

            "spread_change_bp":
                float(
                    snapshot.funding
                    .spread_change_bp
                ),
        },

        # -----------------------------------------------------
        # FUNDING HISTORICAL STATISTICS
        # -----------------------------------------------------

        "spread_statistics": {
            "observations_used":
                snapshot.spread_statistics
                .observations_used,

            "current_spread_bp":
                float(
                    snapshot.spread_statistics
                    .current_spread_bp
                ),

            "average_30d_bp":
                float(
                    snapshot.spread_statistics
                    .average_30d_bp
                ),

            "average_60d_bp":
                float(
                    snapshot.spread_statistics
                    .average_60d_bp
                ),

            "minimum_60d_bp":
                float(
                    snapshot.spread_statistics
                    .minimum_60d_bp
                ),

            "maximum_60d_bp":
                float(
                    snapshot.spread_statistics
                    .maximum_60d_bp
                ),

            "percentile_60d":
                snapshot.spread_statistics
                .percentile_60d,

            "zscore_60d":
                snapshot.spread_statistics
                .zscore_60d,
        },

        # -----------------------------------------------------
        # SYSTEM LIQUIDITY SNAPSHOT
        # -----------------------------------------------------

        "system_liquidity": {
            "observation_date":
                snapshot.system_liquidity
                .observation_date
                .isoformat(),

            "reserve_balances_billions":
                float(
                    snapshot.system_liquidity
                    .reserve_balances_billions
                ),

            "on_rrp_billions":
                float(
                    snapshot.system_liquidity
                    .on_rrp_billions
                ),

            "tga_billions":
                float(
                    snapshot.system_liquidity
                    .tga_billions
                ),

            "net_liquidity_proxy_billions":
                float(
                    snapshot.system_liquidity
                    .net_liquidity_proxy_billions
                ),

            "weekly_change_billions":
                float(
                    snapshot.system_liquidity
                    .weekly_change_billions
                ),

            "four_week_change_billions":
                float(
                    snapshot.system_liquidity
                    .four_week_change_billions
                ),

            "reserve_4_week_contribution_billions":
                float(
                    snapshot.system_liquidity
                    .reserve_4_week_contribution_billions
                ),

            "rrp_4_week_contribution_billions":
                float(
                    snapshot.system_liquidity
                    .rrp_4_week_contribution_billions
                ),

            "tga_4_week_contribution_billions":
                float(
                    snapshot.system_liquidity
                    .tga_4_week_contribution_billions
                ),
        },

        # -----------------------------------------------------
        # SYSTEM LIQUIDITY HISTORY
        # -----------------------------------------------------

        "system_liquidity_history": {
            "observations_used":
                snapshot.system_liquidity_history
                .observations_used,

            "current_proxy_billions":
                float(
                    snapshot.system_liquidity_history
                    .current_proxy_billions
                ),

            "four_week_change_billions":
                float(
                    snapshot.system_liquidity_history
                    .four_week_change_billions
                ),

            "thirteen_week_change_billions":
                float(
                    snapshot.system_liquidity_history
                    .thirteen_week_change_billions
                ),

            "average_13_week_billions":
                float(
                    snapshot.system_liquidity_history
                    .average_13_week_billions
                ),

            "average_52_week_billions":
                float(
                    snapshot.system_liquidity_history
                    .average_52_week_billions
                ),

            "minimum_52_week_billions":
                float(
                    snapshot.system_liquidity_history
                    .minimum_52_week_billions
                ),

            "maximum_52_week_billions":
                float(
                    snapshot.system_liquidity_history
                    .maximum_52_week_billions
                ),

            "percentile_52_week":
                snapshot.system_liquidity_history
                .percentile_52_week,

            "zscore_52_week":
                snapshot.system_liquidity_history
                .zscore_52_week,
        },

        # -----------------------------------------------------
        # MORNING BRIEF
        # -----------------------------------------------------

        "morning_brief": {
            "headline":
                snapshot.morning_brief.headline,

            "summary":
                snapshot.morning_brief.summary,

            "what_matters":
                snapshot.morning_brief.what_matters,

            "what_to_watch":
                snapshot.morning_brief.what_to_watch,
        },
        # =============================================================
        # INTELLIGENT LIQUIDITY INTERPRETATION
        # =============================================================

        "liquidity_interpretation":
            snapshot.liquidity_interpretation,

        # -----------------------------------------------------
        # MARKET NEWS / NARRATIVE
        # -----------------------------------------------------

        "market_narrative":
            snapshot.market_narrative,
    }


# =============================================================
# FUNDING HISTORY
# =============================================================


@router.get("/funding/history")
def funding_history(
    observations: int = Query(
        default=60,
        ge=2,
        le=500,
    )
):

    history = get_funding_history(
        observation_count=observations
    )

    return [
        {
            "date":
                point.observation_date
                .isoformat(),

            "sofr":
                float(
                    point.sofr
                ),

            "effr":
                float(
                    point.effr
                ),

            "spread_bp":
                float(
                    point.spread_basis_points
                ),
        }

        for point in history
    ]
# =============================================================
# DATA PROVIDER HEALTH
# Operational status only — independent of liquidity assessments
# =============================================================

@router.get("/data-health")
def get_data_health():
    return {
        "components": get_production_refresh_health()
    }


# =============================================================
# LIQUIDITY PRESSURE SCORE v1 — SHADOW / READ ONLY
# Kept separate from /api/snapshot so a scoring issue cannot
# prevent the existing dashboard snapshot from loading.
# =============================================================

@router.get("/pressure/v1")
def get_liquidity_pressure_v1():
    """Current eight-factor numerical assessment (research/shadow)."""
    from datetime import datetime, timezone
    from backend.scoring.calibration_v1 import assess_pressure_v1
    from backend.scoring.service import calculate_pressure_score

    report = calculate_pressure_score(strict=False)
    assessment = assess_pressure_v1(report)

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "mode": "shadow",
        "calibration": assessment.to_dict(),
    }


# =============================================================
# LIQUIDITY PRESSURE SCORE v2 — INDEPENDENT SHADOW API
# =============================================================
@router.get("/pressure/v2")
def get_liquidity_pressure_v2():
    """Research candidate: reserves + ON RRP, unweighted TGA diagnostic."""
    from backend.scoring.model_v2 import get_v2_shadow_payload
    return get_v2_shadow_payload()



@router.get("/pressure/integrated")
def integrated_pressure_shadow():

    from backend.database.connection import engine

    from backend.services.shadow_assessment_store import (
        latest_published_assessment,
    )

    return latest_published_assessment(engine)
