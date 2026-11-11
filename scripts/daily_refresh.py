from __future__ import annotations

from datetime import (
    datetime,
    timezone,
)

from backend.assessments.engine import (
    build_liquidity_assessment,
)

from backend.commentary.interpretation_storage import (
    save_liquidity_interpretation,
)

from backend.commentary.liquidity_interpreter import (
    interpret_liquidity,
)

from backend.services.market_data_refresh import (
    refresh_market_data,
)
from backend.commentary.interpretation_context import (
    build_interpretation_context,
)

from backend.services.daily_snapshot import (
    build_daily_snapshot,
)


# =============================================================
# LIQUIDITY INTERPRETATION
# =============================================================


def _refresh_liquidity_interpretation() -> dict[str, object]:
    """
    Build and store the current AI liquidity interpretation.

    Interpretation is downstream of the deterministic market-data,
    metric, signal and assessment layers.

    Required market evidence must be current according to its
    publication cadence before a new interpretation may be
    generated or stored.

    Failure here must never cause the market-data refresh itself
    to fail.

    If required evidence is stale, or if the model call falls back
    to deterministic commentary, do not overwrite the most recent
    successfully generated AI interpretation.
    """

    try:

        # -----------------------------------------------------
        # CURRENT DETERMINISTIC SNAPSHOT
        # -----------------------------------------------------

        snapshot = (
            build_daily_snapshot()
        )

        assessment = (
            snapshot.assessment
        )

        treasury_available = (
            assessment.factor(
                "treasury_market_activity"
            ).verdict != "Unavailable"
        )
        # -----------------------------------------------------
        # EXACT INTERPRETATION CONTEXT
        # -----------------------------------------------------

        context = (
            build_interpretation_context(
                assessment=assessment
            )
        )

        # -----------------------------------------------------
        # REQUIRED EVIDENCE FRESHNESS
        # -----------------------------------------------------

        funding_freshness = (
            snapshot.funding_freshness
        )

        system_freshness = (
            snapshot.system_liquidity_freshness
        )

        freshness_validated = (
            funding_freshness.is_current
            and system_freshness.is_current
            and treasury_available
        )

        context[
            "evidence_freshness"
        ] = {
            "validated":
                freshness_validated,

            "funding": {
                "observation_date":
                    funding_freshness
                    .observation_date
                    .isoformat(),

                "expected_observation_date":
                    funding_freshness
                    .expected_observation_date
                    .isoformat(),

                "business_days_stale":
                    funding_freshness
                    .business_days_stale,

                "is_current":
                    funding_freshness
                    .is_current,

                "status":
                    funding_freshness
                    .label,

                "blocking":
                    True,
            },

            "system_liquidity": {
                "observation_date":
                    system_freshness
                    .observation_date
                    .isoformat(),

                "expected_observation_date":
                    system_freshness
                    .expected_observation_date
                    .isoformat(),

                "business_days_stale":
                    system_freshness
                    .business_days_stale,

                "is_current":
                    system_freshness
                    .is_current,

                "status":
                    system_freshness
                    .label,

                "blocking":
                    True,
            },
        }

        context["evidence_freshness"]["treasury_market_activity"] = {
           "is_current": treasury_available,
        "status": (
            "Available"
            if treasury_available
            else "Unavailable"
        ),
        "blocking": True,
        }

        # -----------------------------------------------------
        # FRESHNESS GATE
        # -----------------------------------------------------

        if not freshness_validated:

            stale_inputs: list[str] = []

            if not funding_freshness.is_current:
                stale_inputs.append(
                    "funding"
                )

            if not system_freshness.is_current:
                stale_inputs.append(
                    "system_liquidity"
                )

            if not treasury_available:
                stale_inputs.append(
                    "treasury_market_activity"
                )

            print()

            print(
                "Liquidity interpretation:"
                " skipped — required evidence is stale."
            )

            print(
                "Stale required inputs: "
                + ", ".join(
                    stale_inputs
                )
            )

            print(
                "Stored AI interpretation was not overwritten."
            )

            return {
                "status":
                    "skipped_stale_inputs",

                "saved":
                    False,

                "stale_inputs":
                    stale_inputs,
            }

        # -----------------------------------------------------
        # AI INTERPRETATION
        # -----------------------------------------------------

        interpretation = (
            interpret_liquidity(
                assessment=assessment,
                packet=context,
            )
        )

        if interpretation.fallback_used:

            print()

            print(
                "Liquidity interpretation:"
                " AI unavailable — fallback generated."
            )

            print(
                "Stored AI interpretation was not overwritten."
            )

            return {
                "status": "fallback",
                "saved": False,
                "model": interpretation.model,
            }

        # -----------------------------------------------------
        # STORE EXACT MODEL CONTEXT + RESULT
        # -----------------------------------------------------

        saved = (
            save_liquidity_interpretation(
                interpretation=
                    interpretation,

                assessment=
                    assessment,

                context=
                    context,
            )
        )

        print()

        print(
            "Liquidity interpretation:"
            " generated and stored."
        )

        print(
            "Overall verdict: "
            f"{saved['overall_verdict']}"
        )

        print(
            "Overall confidence: "
            f"{saved['overall_confidence']}"
        )

        print(
            "Model: "
            f"{saved['model']}"
        )

        return {
            "status": "stored",
            "saved": True,
            **saved,
        }

    except Exception as exc:

        import traceback
        traceback.print_exc()

        print()

        print(
            "Liquidity interpretation refresh failed: "
            f"{exc}"
        )

        print(
            "Market-data refresh remains valid."
        )

        return {
            "status": "failed",
            "saved": False,
            "error": str(exc),
        }


# =============================================================
# DAILY REFRESH
# =============================================================


def daily_refresh() -> None:
    """
    Run the Liquidity Monitor production refresh.

    Sequence:

        1. Refresh market data
        2. Build deterministic eight-factor assessment
        3. Generate AI cross-factor interpretation
        4. Store successful interpretation

    The deterministic framework remains authoritative.

    AI interpretation is an explanatory layer only and cannot
    cause the market-data refresh to fail.
    """

    started_at = datetime.now(
        timezone.utc
    )

    print()

    print(
        "Liquidity Monitor Daily Refresh"
    )

    print(
        "=" * 72
    )

    print(
        "Started: "
        f"{started_at.isoformat()}"
    )

    # ---------------------------------------------------------
    # MARKET DATA
    # ---------------------------------------------------------

    try:

        result = (
            refresh_market_data()
        )

    except Exception as exc:

        import traceback
        traceback.print_exc()

        print()

        print(
            "=" * 72
        )

        print(
            "DAILY REFRESH FAILED"
        )

        print(
            "=" * 72
        )

        print()

        print(
            f"Error: {exc}"
        )

        raise

    # ---------------------------------------------------------
    # REFRESH STATUS AND INTERPRETATION
    # ---------------------------------------------------------

    if result.status == "complete":
        interpretation_result = (
            _refresh_liquidity_interpretation()
        )
    else:
        interpretation_result = {
            "status": "skipped_provider_failure",
            "saved": False,
        }

        print()
        print(
            "Liquidity interpretation skipped: "
            "one or more providers failed."
        )
        print(
            "Last stored AI interpretation preserved."
        )

    # ---------------------------------------------------------
    # COMPLETE
    # ---------------------------------------------------------

    completed_at = datetime.now(
        timezone.utc
    )

    print()

    print(
        "=" * 72
    )

    print(
        f"DAILY REFRESH {result.status.upper()}"
    )

    print(
        "=" * 72
    )

    print()

    print(
        "Providers refreshed: "
        f"{result.provider_count}"
    )

    print(
        "Catalog series refreshed: "
        f"{result.series_count}"
    )

    print(
        "Observations inserted: "
        f"{result.inserted}"
    )

    print()

    print(
        "Structured datasets refreshed: "
        f"{result.structured_dataset_count}"
    )

    print(
        "Structured records inserted: "
        f"{result.structured_inserted}"
    )

    print(
        "Structured records updated: "
        f"{result.structured_updated}"
    )

    print(
        "Structured records skipped: "
        f"{result.structured_skipped}"
    )

    print(
        "Observations skipped: "
        f"{result.skipped}"
    )

    print()

    print(
        "Interpretation status: "
        f"{interpretation_result['status']}"
    )

    print(
        "Interpretation stored: "
        f"{interpretation_result['saved']}"
    )

    print()

    print(
        "Completed: "
        f"{completed_at.isoformat()}"
    )
    print()
    print(f"Overall status: {result.status}")

    if result.failed_components:
        print("Failed components:")

        for component in result.failed_components:
            print(f"  ✗ {component}")

    if result.status != "complete":
        raise RuntimeError(
            "Daily refresh did not complete successfully: "
            f"{result.status}; "
            f"failed components: "
            f"{', '.join(result.failed_components)}"
        )


# =============================================================
# DIRECT EXECUTION
# =============================================================


if __name__ == "__main__":
    daily_refresh()