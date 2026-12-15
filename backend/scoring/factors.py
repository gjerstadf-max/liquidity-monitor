from __future__ import annotations

from math import isfinite


def interpolate(
    value: float,
    anchors: tuple[tuple[float, float], ...],
) -> float:
    """
    Piecewise-linear interpolation using fixed scoring anchors.

    Values outside the anchor range are capped at the
    corresponding endpoint.
    """
    value = float(value)

    if not isfinite(value):
        raise ValueError("Scoring input must be finite.")

    if value <= anchors[0][0]:
        return anchors[0][1]

    for (x0, y0), (x1, y1) in zip(
        anchors[:-1],
        anchors[1:],
    ):
        if value <= x1:
            fraction = (value - x0) / (x1 - x0)
            return y0 + fraction * (y1 - y0)

    return anchors[-1][1]


FUNDING_ECONOMIC_ANCHORS = (
    (0.0, 0.0),
    (3.0, 25.0),
    (6.0, 50.0),
    (10.0, 75.0),
    (15.0, 100.0),
)

FUNDING_STATISTICAL_ANCHORS = (
    (0.0, 0.0),
    (1.25, 25.0),
    (2.0, 50.0),
    (3.0, 75.0),
    (5.0, 100.0),
)

COMMERCIAL_PAPER_ANCHORS = (
    (0.0, 0.0),
    (50.0, 10.0),
    (75.0, 25.0),
    (100.0, 50.0),
    (200.0, 75.0),
    (250.0, 100.0),
)


def score_funding(
    spread_bp: float,
    zscore_60d: float,
) -> float:
    """
    Funding Pressure Score, 0-100.

    Economic spread magnitude establishes the base score.
    Positive statistical abnormality can add a limited
    incremental adjustment, without diluting the base score.
    """
    economic = interpolate(
        spread_bp,
        FUNDING_ECONOMIC_ANCHORS,
    )

    statistical = interpolate(
        zscore_60d,
        FUNDING_STATISTICAL_ANCHORS,
    )

    score = economic + 0.20 * max(
        0.0,
        statistical - economic,
    )

    return min(100.0, score)


def score_commercial_paper(
    spread_bp: float,
) -> float:
    """
    Commercial Paper Pressure Score, 0-100.

    Uses economic spread magnitude.
    Statistical Watch conditions remain part of the
    existing categorical assessment, not this numeric score.
    """
    return interpolate(
        spread_bp,
        COMMERCIAL_PAPER_ANCHORS,
    )


# ============================================================
# BANK FUNDING
# ============================================================

BANK_PRIMARY_CREDIT_ANCHORS = (
    (0.00, 0.0),
    (0.10, 25.0),
    (0.25, 40.0),
    (0.50, 60.0),
    (0.75, 85.0),
    (1.00, 100.0),
)

BANK_SMALL_DEPOSIT_DECLINE_ANCHORS = (
    (0.0, 0.0),
    (1.0, 5.0),
    (2.0, 10.0),
)

BANK_MIGRATION_ANCHORS = (
    (0.0, 0.0),
    (1.5, 3.0),
    (2.5, 5.0),
)


def score_bank_funding(
    primary_credit_pct_deposits: float,
    small_bank_deposits_4w_pct: float,
    small_minus_large_4w_pp: float,
) -> float:
    """
    Bank Funding Pressure Score, 0-100.

    Primary credit usage is the main driver.
    Deposit deterioration adds at most 15 points.
    """

    values = (
        primary_credit_pct_deposits,
        small_bank_deposits_4w_pct,
        small_minus_large_4w_pp,
    )

    if not all(isfinite(float(v)) for v in values):
        raise ValueError("Bank funding inputs must be finite.")

    if primary_credit_pct_deposits < 0:
        raise ValueError("Primary credit ratio cannot be negative.")

    primary = interpolate(
        primary_credit_pct_deposits,
        BANK_PRIMARY_CREDIT_ANCHORS,
    )

    deposit_decline = max(
        0.0,
        -small_bank_deposits_4w_pct,
    )

    migration = max(
        0.0,
        -small_minus_large_4w_pp,
    )

    deposit_support = (
        interpolate(
            deposit_decline,
            BANK_SMALL_DEPOSIT_DECLINE_ANCHORS,
        )
        +
        interpolate(
            migration,
            BANK_MIGRATION_ANCHORS,
        )
    )

    return min(
        100.0,
        primary + min(15.0, deposit_support),
    )


# ============================================================
# GLOBAL DOLLAR FUNDING
# ============================================================

GLOBAL_SWAP_ANCHORS = (
    (0.0, 0.0),
    (10.0, 25.0),
    (50.0, 50.0),
    (250.0, 85.0),
    (500.0, 100.0),
)

GLOBAL_FIMA_ANCHORS = (
    (0.0, 0.0),
    (5.0, 5.0),
    (25.0, 15.0),
)


def score_global_dollar_funding(
    swap_usage_billions: float,
    fima_repo_billions: float,
) -> float:
    """
    Global Dollar Funding Pressure Score, 0-100.

    Swap-line usage drives the core severity.
    FIMA usage provides a capped supporting adjustment.
    """

    values = (
        swap_usage_billions,
        fima_repo_billions,
    )

    if not all(isfinite(float(v)) for v in values):
        raise ValueError(
            "Global dollar funding inputs must be finite."
        )

    if any(v < 0 for v in values):
        raise ValueError(
            "Facility usage cannot be negative."
        )

    swap_score = interpolate(
        swap_usage_billions,
        GLOBAL_SWAP_ANCHORS,
    )

    fima_support = interpolate(
        fima_repo_billions,
        GLOBAL_FIMA_ANCHORS,
    )

    return min(
        100.0,
        swap_score + min(15.0, fima_support),
    )


# ============================================================
# SYSTEM LIQUIDITY
# ============================================================

SYSTEM_LIQUIDITY_LEVEL_ANCHORS = (
    (0.0, 100.0),
    (10.0, 65.0),
    (25.0, 30.0),
    (50.0, 0.0),
    (100.0, 0.0),
)

SYSTEM_LIQUIDITY_4W_ANCHORS = (
    (0.0, 0.0),
    (150.0, 35.0),
    (300.0, 70.0),
    (500.0, 100.0),
)

SYSTEM_LIQUIDITY_13W_ANCHORS = (
    (0.0, 0.0),
    (150.0, 20.0),
    (400.0, 65.0),
    (600.0, 100.0),
)


def score_system_liquidity(
    percentile_52w: float,
    change_4w_billions: float,
    change_13w_billions: float,
) -> float:
    """
    System Liquidity Pressure Score, 0-100.

    Inputs:
      percentile_52w:
        Percentile of the liquidity proxy, 0-100.

      change_4w_billions:
        Signed four-week change in billions of dollars.

      change_13w_billions:
        Signed thirteen-week change in billions.

    Low liquidity percentiles and large contractions
    increase the score.

    This is an independent numerical diagnostic;
    it does not modify the existing categorical signal.
    """

    values = (
        percentile_52w,
        change_4w_billions,
        change_13w_billions,
    )

    if not all(isfinite(float(v)) for v in values):
        raise ValueError(
            "System liquidity inputs must be finite."
        )

    if not 0 <= percentile_52w <= 100:
        raise ValueError(
            "Liquidity percentile must be between 0 and 100."
        )

    level_score = interpolate(
        percentile_52w,
        SYSTEM_LIQUIDITY_LEVEL_ANCHORS,
    )

    contraction_4w = max(
        0.0,
        -change_4w_billions,
    )

    contraction_13w = max(
        0.0,
        -change_13w_billions,
    )

    four_week_score = interpolate(
        contraction_4w,
        SYSTEM_LIQUIDITY_4W_ANCHORS,
    )

    thirteen_week_score = interpolate(
        contraction_13w,
        SYSTEM_LIQUIDITY_13W_ANCHORS,
    )

    return (
        0.55 * level_score
        + 0.30 * four_week_score
        + 0.15 * thirteen_week_score
    )


# ============================================================
# REPO MARKET PRESSURE
# ============================================================

REPO_OBFR_ANCHORS = (
    (0.0, 0.0),
    (10.0, 45.0),
    (20.0, 80.0),
    (30.0, 100.0),
)

REPO_SEGMENTATION_ANCHORS = (
    (0.0, 0.0),
    (3.0, 45.0),
    (5.0, 80.0),
    (10.0, 100.0),
)

REPO_IQR_ANCHORS = (
    (0.0, 0.0),
    (10.0, 45.0),
    (20.0, 80.0),
    (40.0, 100.0),
)

REPO_UPPER_TAIL_ANCHORS = (
    (0.0, 0.0),
    (30.0, 45.0),
    (100.0, 80.0),
    (150.0, 100.0),
)


def score_repo_market_pressure(
    *,
    sofr_obfr_bp: float,
    sofr_tgcr_bp: float,
    sofr_bgcr_bp: float,
    sofr_iqr_bp: float,
    sofr_upper_tail_bp: float,
) -> float:
    """
    Repo Market Pressure Score, 0-100.

    Three economic dimensions:
      40% secured/unsecured funding differential
      30% repo market segmentation
      30% transaction dispersion

    A capped convergence adjustment rewards
    simultaneous pressure across all three dimensions.

    Negative funding differentials do not contribute
    positive repo pressure in this version.
    """

    inputs = (
        sofr_obfr_bp,
        sofr_tgcr_bp,
        sofr_bgcr_bp,
        sofr_iqr_bp,
        sofr_upper_tail_bp,
    )

    if not all(isfinite(float(v)) for v in inputs):
        raise ValueError(
            "Repo scoring inputs must be finite."
        )

    if sofr_iqr_bp < 0 or sofr_upper_tail_bp < 0:
        raise ValueError(
            "Repo dispersion inputs cannot be negative."
        )

    funding = interpolate(
        sofr_obfr_bp,
        REPO_OBFR_ANCHORS,
    )

    segmentation = max(
        interpolate(
            sofr_tgcr_bp,
            REPO_SEGMENTATION_ANCHORS,
        ),
        interpolate(
            sofr_bgcr_bp,
            REPO_SEGMENTATION_ANCHORS,
        ),
    )

    dispersion = max(
        interpolate(
            sofr_iqr_bp,
            REPO_IQR_ANCHORS,
        ),
        interpolate(
            sofr_upper_tail_bp,
            REPO_UPPER_TAIL_ANCHORS,
        ),
    )

    base = (
        0.40 * funding
        + 0.30 * segmentation
        + 0.30 * dispersion
    )

    convergence = 0.10 * min(
        funding,
        segmentation,
        dispersion,
    )

    return min(100.0, base + convergence)


# ============================================================
# TREASURY INTERMEDIATION
# ============================================================

TREASURY_INTERMEDIATION_Z_ANCHORS = (
    (0.0, 0.0),
    (1.0, 10.0),
    (2.0, 50.0),
    (3.0, 80.0),
    (4.0, 100.0),
)


def score_treasury_intermediation(
    *,
    balance_sheet_adjustment_z: float,
    intermediation_load_z: float,
    settlement_friction_z: float,
) -> float:
    """
    Treasury Intermediation Pressure Score, 0-100.

    Inputs are the three dimension z-scores from
    TreasuryIntermediationDiagnostics.

    Balance-sheet adjustment must already use the
    absolute value of the dealer-position change z-score.

    Negative intermediation-load and settlement-friction
    values contribute zero pressure.

    An isolated extreme cannot produce a very high
    numerical score. Convergence increases pressure.
    """

    values = (
        balance_sheet_adjustment_z,
        intermediation_load_z,
        settlement_friction_z,
    )

    if not all(isfinite(float(v)) for v in values):
        raise ValueError(
            "Treasury intermediation inputs must be finite."
        )

    if balance_sheet_adjustment_z < 0:
        raise ValueError(
            "Balance-sheet adjustment z must be absolute."
        )

    balance_sheet = interpolate(
        balance_sheet_adjustment_z,
        TREASURY_INTERMEDIATION_Z_ANCHORS,
    )

    load = interpolate(
        intermediation_load_z,
        TREASURY_INTERMEDIATION_Z_ANCHORS,
    )

    friction = interpolate(
        settlement_friction_z,
        TREASURY_INTERMEDIATION_Z_ANCHORS,
    )

    base = (
        0.25 * balance_sheet
        + 0.25 * load
        + 0.50 * friction
    )

    convergence = 0.10 * min(
        balance_sheet,
        load,
        friction,
    )

    return min(100.0, base + convergence)


# ============================================================
# TREASURY MARKET ACTIVITY
# ============================================================

TREASURY_SUPPLY_ANCHORS = (
    (0.0, 0.0),
    (1.0, 30.0),
    (1.5, 45.0),
    (2.0, 75.0),
    (3.0, 100.0),
)

TREASURY_ABSORPTION_ANCHORS = (
    (0.0, 0.0),
    (1.0, 25.0),
    (1.5, 50.0),
    (2.5, 85.0),
    (3.5, 100.0),
)


def score_treasury_market_activity(
    *,
    supply_z_52w: float,
    absorption_z: float,
) -> float:
    """
    Treasury Market Activity Pressure Score, 0-100.

    Auction absorption is the primary stress indicator.

    Supply alone is capped at 25 points.

    Simultaneous supply and absorption pressure
    increases the numerical score.

    Negative z-scores do not generate positive
    pressure in this version.
    """

    values = (
        supply_z_52w,
        absorption_z,
    )

    if not all(isfinite(float(v)) for v in values):
        raise ValueError(
            "Treasury market activity inputs must be finite."
        )

    supply = interpolate(
        supply_z_52w,
        TREASURY_SUPPLY_ANCHORS,
    )

    absorption = interpolate(
        absorption_z,
        TREASURY_ABSORPTION_ANCHORS,
    )

    primary = max(
        absorption,
        0.25 * supply,
    )

    interaction = 0.20 * min(
        absorption,
        supply,
    )

    return min(
        100.0,
        primary + interaction,
    )
