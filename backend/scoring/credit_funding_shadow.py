"""Exact-vintage credit and funding factor shadow calculations."""

from datetime import date, timedelta
from decimal import Decimal
from statistics import mean, pstdev

from backend.services.freshness import is_fed_business_day
from backend.services.point_in_time import load_exact_vintage_series

from backend.scoring.factors import (
    score_commercial_paper,
    score_global_dollar_funding,
    score_bank_funding,
)

VERSION = "credit-funding-shadow-v1"

FIMA_START = date(2020, 4, 6)

CP_MAX_ADDITIONAL_LAG = 2
FACILITY_MAX_AGE = 14
DEPOSIT_MAX_AGE = 21


def clean(series, cutoff):
    result = {}

    for day, value in series.items():
        if day > cutoff or value is None:
            continue

        v = Decimal(str(value))

        if not v.is_finite():
            raise ValueError(f"Nonfinite observation: {day}")

        result[day] = v

    return result


def previous_business_day(day):
    day -= timedelta(days=1)

    while not is_fed_business_day(day):
        day -= timedelta(days=1)

    return day


def business_days_between(start, end):
    count = 0

    while start < end:
        start += timedelta(days=1)

        if is_fed_business_day(start):
            count += 1

    return count


def check_age(anchor, assessment, maximum, label):
    age = (assessment - anchor).days

    if not 0 <= age <= maximum:
        raise RuntimeError(
            f"{label}: source age {age} days; limit {maximum}"
        )

    return age


def calculate_commercial_paper(data, assessment):

    expected = previous_business_day(
        previous_business_day(assessment)
    )

    aa = clean(
        data["cp_aa_nonfinancial_30d"], expected
    )

    a2p2 = clean(
        data["cp_a2p2_nonfinancial_30d"], expected
    )

    days = sorted(
        set(aa) & set(a2p2), reverse=True
    )[:60]

    if len(days) != 60:
        raise RuntimeError(
            "Insufficient common commercial-paper history"
        )

    anchor = days[0]

    lag = business_days_between(anchor, expected)

    if lag > CP_MAX_ADDITIONAL_LAG:
        raise RuntimeError(
            f"Commercial paper stale: additional lag {lag}"
        )

    spreads = [
        float((a2p2[d] - aa[d]) * 100)
        for d in days
    ]

    current = spreads[0]
    sd = pstdev(spreads)

    z = (current - mean(spreads)) / sd if sd else 0.0

    percentile = (
        sum(v <= current for v in spreads) / 60 * 100
    )

    return {
        "score": score_commercial_paper(current),
        "observation_date": anchor.isoformat(),
        "expected_observation_date": expected.isoformat(),
        "additional_lag_business_days": lag,
        "candidate_freshness_usable": True,
        "observations_used": 60,
        "aa_rate": float(aa[anchor]),
        "a2p2_rate": float(a2p2[anchor]),
        "spread_bp": current,
        "zscore_60obs": z,
        "percentile_60obs": percentile,
        "spread_change_1obs_bp": current - spreads[1],
        "spread_change_5obs_bp": current - spreads[5],
        "spread_change_20obs_bp": current - spreads[20],
        "spread_average_20obs_bp": mean(spreads[:20]),
        "spread_average_60obs_bp": mean(spreads),
        "nominal_publication_calendar_verified": False,
    }


def facility_diagnostics(series, anchor):

    def change(weeks):
        previous = anchor - timedelta(weeks=weeks)

        if previous not in series:
            return None

        return float(series[anchor] - series[previous])

    dates = sorted(series)[-4:]

    return {
        "change_1w_billions": change(1),
        "change_4w_billions": change(4),
        "maximum_4obs_billions": float(
            max(series[d] for d in dates)
        ),
        "window_observations": len(dates),
        "window_contiguous": (
            len(dates) == 4
            and (dates[-1] - dates[0]).days == 21
        ),
    }


def calculate_global_dollar_funding(data, assessment):

    cutoff = assessment - timedelta(days=1)

    swaps = clean(
        data["central_bank_liquidity_swaps"], cutoff
    )

    if not swaps:
        raise RuntimeError("Missing swap observations")

    sd = max(swaps)
    sv = float(swaps[sd])

    swap_age = check_age(
        sd, assessment, FACILITY_MAX_AGE, "Swaps"
    )

    applicable = assessment >= FIMA_START

    fd = None
    fv = 0.0
    fima_age = None
    fima_diag = None

    if applicable:

        fima = {
            d: v for d, v in clean(
                data.get("fima_repo", {}), cutoff
            ).items()
            if d >= FIMA_START
        }

        if not fima:
            raise RuntimeError(
                "Missing operational-period FIMA"
            )

        fd = max(fima)
        fv = float(fima[fd])

        fima_age = check_age(
            fd, assessment, FACILITY_MAX_AGE, "FIMA"
        )

        fima_diag = facility_diagnostics(fima, fd)

    score = score_global_dollar_funding(sv, fv)
    swap_only = score_global_dollar_funding(sv, 0)

    return {
        "score": score,
        "observation_date": (
            min(sd, fd) if fd else sd
        ).isoformat(),
        "swap_date": sd.isoformat(),
        "fima_date": fd.isoformat() if fd else None,
        "swap_age_days": swap_age,
        "fima_age_days": fima_age,
        "swap_usage_billions": sv,
        "fima_repo_billions": fv,
        "fima_applicable": applicable,
        "swap_only_score": swap_only,
        "fima_increment_after_cap": score - swap_only,
        "swap_diagnostics": facility_diagnostics(swaps, sd),
        "fima_diagnostics": fima_diag,
    }


def calculate_bank_funding(data, assessment):

    cutoff = assessment - timedelta(days=1)

    primary = clean(
        data["fed_primary_credit"], cutoff
    )

    small = clean(
        data["bank_deposits_small"], cutoff
    )

    large = clean(
        data["bank_deposits_large"], cutoff
    )

    time_deposits = clean(
        data.get("bank_large_time_deposits_small", {}),
        cutoff,
    )

    common = set(small) & set(large)

    if not primary or not common:
        raise RuntimeError("Missing bank-funding inputs")

    pd = max(primary)
    dd = max(common)

    primary_age = check_age(
        pd, assessment, FACILITY_MAX_AGE, "Primary credit"
    )

    deposit_age = check_age(
        dd, assessment, DEPOSIT_MAX_AGE, "Deposits"
    )

    required = {
        dd - timedelta(weeks=w)
        for w in range(14)
    }

    if not required <= common:
        raise RuntimeError(
            "Incomplete weekly deposit history"
        )

    if any(
        small[d] <= 0 or large[d] <= 0
        for d in required
    ):
        raise ValueError("Nonpositive deposit balance")

    def change(series, weeks):
        prior = dd - timedelta(weeks=weeks)

        return float(
            (series[dd] / series[prior] - 1) * 100
        )

    ratio = float(
        primary[pd] / (small[dd] + large[dd]) * 100
    )

    s4 = change(small, 4)
    l4 = change(large, 4)
    relative = s4 - l4

    time_share = None
    time_share_change = None

    previous = dd - timedelta(weeks=4)

    if dd in time_deposits:

        time_share = float(
            time_deposits[dd] / small[dd] * 100
        )

        if previous in time_deposits:

            prior_share = float(
                time_deposits[previous]
                / small[previous] * 100
            )

            time_share_change = time_share - prior_share

    return {
        "score": score_bank_funding(ratio, s4, relative),
        "observation_date": min(pd, dd).isoformat(),
        "primary_credit_date": pd.isoformat(),
        "deposit_date": dd.isoformat(),
        "primary_credit_age_days": primary_age,
        "deposit_age_days": deposit_age,
        "primary_credit_billions": float(primary[pd]),
        "primary_credit_pct_deposits": ratio,
        "small_bank_deposits_billions": float(small[dd]),
        "large_bank_deposits_billions": float(large[dd]),
        "small_bank_deposits_1w_pct": change(small, 1),
        "large_bank_deposits_1w_pct": change(large, 1),
        "small_bank_deposits_4w_pct": s4,
        "large_bank_deposits_4w_pct": l4,
        "small_bank_deposits_13w_pct": change(small, 13),
        "large_bank_deposits_13w_pct": change(large, 13),
        "small_minus_large_4w_pp": relative,
        "primary_only_score": score_bank_funding(ratio, 0, 0),
        "deposit_only_score": score_bank_funding(0, s4, relative),
        "time_deposit_share_pct": time_share,
        "time_deposit_share_change_4w_pp": time_share_change,
        "aligned_deposit_weeks": 14,
    }


def get_credit_funding_shadow(session, assessment):

    specs = [
        (
            "commercial_paper",
            calculate_commercial_paper,
            [
                "cp_aa_nonfinancial_30d",
                "cp_a2p2_nonfinancial_30d",
            ],
        ),
        (
            "global_dollar_funding",
            calculate_global_dollar_funding,
            ["central_bank_liquidity_swaps"] + (
                ["fima_repo"] if assessment >= FIMA_START else []
            ),
        ),
        (
            "bank_funding",
            calculate_bank_funding,
            [
                "fed_primary_credit",
                "bank_deposits_small",
                "bank_deposits_large",
            ],
        ),
    ]

    result = {
        "version": VERSION,
        "assessment_date": assessment.isoformat(),
        "vintage_date": (
            assessment - timedelta(days=1)
        ).isoformat(),
        "intraday_publication_verified": False,
        "research_only": True,
    }

    def load(symbol):
        return dict(
            load_exact_vintage_series(
                session, symbol, assessment
            )
        )

    for name, calculate, symbols in specs:

        try:

            data = {
                symbol: load(symbol)
                for symbol in symbols
            }

            if name == "bank_funding":
                try:
                    data["bank_large_time_deposits_small"] = load(
                        "bank_large_time_deposits_small"
                    )
                except RuntimeError:
                    pass

            result[name] = {
                **calculate(data, assessment),
                "available": True,
                "exact_vintage_verified": True,
                "error": None,
            }

        except (RuntimeError, ValueError, ArithmeticError) as exc:

            result[name] = {
                "available": False,
                "score": None,
                "exact_vintage_verified": False,
                "error": f"{type(exc).__name__}: {exc}",
            }

    result["complete"] = all(
        result[name]["available"]
        for name, _, _ in specs
    )

    return result
