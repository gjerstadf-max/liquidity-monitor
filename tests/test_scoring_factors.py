import pytest

from backend.scoring.factors import (
    score_funding,
    score_commercial_paper,
)


def test_funding_normal():
    assert score_funding(0, -0.56) == pytest.approx(0)


def test_funding_economic_stress():
    assert score_funding(10, 0) == pytest.approx(75)


def test_funding_statistical_outlier():
    score = score_funding(2, 3)

    assert 25 < score < 35


def test_funding_monotonic():
    scores = [
        score_funding(spread, 0)
        for spread in (0, 1, 3, 6, 10, 15)
    ]

    assert scores == sorted(scores)


def test_commercial_paper_normal():
    assert score_commercial_paper(15) == pytest.approx(3)


def test_commercial_paper_warning():
    assert score_commercial_paper(100) == pytest.approx(50)


def test_commercial_paper_critical():
    assert score_commercial_paper(200) == pytest.approx(75)


def test_commercial_paper_monotonic():
    scores = [
        score_commercial_paper(spread)
        for spread in (0, 15, 50, 75, 100, 200, 250)
    ]

    assert scores == sorted(scores)


def test_invalid_input():
    with pytest.raises(ValueError):
        score_funding(float("nan"), 0)


from backend.scoring.factors import (
    score_bank_funding,
    score_global_dollar_funding,
)


def test_bank_baseline():
    assert score_bank_funding(0, 0, 0) == pytest.approx(0)


def test_bank_watch_threshold():
    assert score_bank_funding(0.10, 0, 0) == pytest.approx(25)


def test_bank_deposit_confirmation():
    assert score_bank_funding(
        0.25, -1.0, -2.5
    ) == pytest.approx(50)


def test_bank_critical_usage():
    assert score_bank_funding(
        0.75, 0, 0
    ) == pytest.approx(85)


def test_bank_deposits_alone_capped():
    assert score_bank_funding(
        0, -10, -10
    ) == pytest.approx(15)


def test_global_swap_warning():
    assert score_global_dollar_funding(
        50, 0
    ) == pytest.approx(50)


def test_global_swap_critical():
    assert score_global_dollar_funding(
        250, 0
    ) == pytest.approx(85)


def test_global_fima_support_capped():
    assert score_global_dollar_funding(
        0, 100
    ) == pytest.approx(15)


def test_bank_and_global_monotonic():
    bank_scores = [
        score_bank_funding(v, 0, 0)
        for v in (0, 0.10, 0.25, 0.50, 0.75, 1)
    ]

    global_scores = [
        score_global_dollar_funding(v, 0)
        for v in (0, 10, 50, 250, 500)
    ]

    assert bank_scores == sorted(bank_scores)
    assert global_scores == sorted(global_scores)


def test_facility_invalid_inputs():
    with pytest.raises(ValueError):
        score_bank_funding(-0.1, 0, 0)

    with pytest.raises(ValueError):
        score_global_dollar_funding(0, float("nan"))


from backend.scoring.factors import score_system_liquidity


def test_system_liquidity_normal():
    assert score_system_liquidity(
        50, 0, 0
    ) == pytest.approx(0)


def test_system_liquidity_low_level():
    assert score_system_liquidity(
        25, 0, 0
    ) == pytest.approx(16.5)


def test_system_liquidity_4w_contraction():
    assert score_system_liquidity(
        50, -150, 0
    ) == pytest.approx(10.5)


def test_system_liquidity_13w_contraction():
    assert score_system_liquidity(
        50, 0, -150
    ) == pytest.approx(3.0)


def test_system_liquidity_example():
    assert score_system_liquidity(
        25, -152, -72
    ) == pytest.approx(28.58, abs=0.02)


def test_system_liquidity_maximum():
    assert score_system_liquidity(
        0, -500, -600
    ) == pytest.approx(100)


def test_system_liquidity_improving():
    assert score_system_liquidity(
        50, 100, 200
    ) == pytest.approx(0)


def test_system_liquidity_monotonic():
    scores = [
        score_system_liquidity(25, change, -100)
        for change in (0, -50, -150, -300, -500)
    ]

    assert scores == sorted(scores)


def test_system_liquidity_invalid_inputs():
    with pytest.raises(ValueError):
        score_system_liquidity(-1, 0, 0)

    with pytest.raises(ValueError):
        score_system_liquidity(101, 0, 0)

    with pytest.raises(ValueError):
        score_system_liquidity(25, float("nan"), 0)


from backend.scoring.factors import score_repo_market_pressure


def repo_score(obfr, tgcr, bgcr, iqr, tail):
    return score_repo_market_pressure(
        sofr_obfr_bp=obfr,
        sofr_tgcr_bp=tgcr,
        sofr_bgcr_bp=bgcr,
        sofr_iqr_bp=iqr,
        sofr_upper_tail_bp=tail,
    )


def test_repo_normal():
    assert repo_score(0, 0, 0, 0, 0) == pytest.approx(0)


def test_repo_isolated_funding_pressure():
    assert repo_score(10, 0, 0, 0, 0) == pytest.approx(18)


def test_repo_isolated_extreme_limited():
    assert repo_score(30, 0, 0, 0, 0) == pytest.approx(40)


def test_repo_all_meaningful():
    assert repo_score(
        10, 3, 3, 10, 30
    ) == pytest.approx(49.5)


def test_repo_all_strong():
    assert repo_score(
        20, 5, 5, 20, 100
    ) == pytest.approx(88)


def test_repo_maximum():
    assert repo_score(
        30, 10, 10, 40, 150
    ) == pytest.approx(100)


def test_repo_segmentation_not_double_counted():
    one = repo_score(0, 3, 0, 0, 0)
    both = repo_score(0, 3, 3, 0, 0)

    assert one == pytest.approx(both)


def test_repo_dispersion_not_double_counted():
    one = repo_score(0, 0, 0, 10, 0)
    both = repo_score(0, 0, 0, 10, 30)

    assert one == pytest.approx(both)


def test_repo_negative_spreads():
    assert repo_score(-5, -2, -1, 0, 0) == pytest.approx(0)


def test_repo_monotonic():
    scores = [
        repo_score(v, 3, 3, 10, 30)
        for v in (0, 5, 10, 15, 20, 30)
    ]

    assert scores == sorted(scores)


def test_repo_invalid_inputs():
    with pytest.raises(ValueError):
        repo_score(float("nan"), 0, 0, 0, 0)

    with pytest.raises(ValueError):
        repo_score(0, 0, 0, -1, 0)


from backend.scoring.factors import score_treasury_intermediation


def intermediation_score(balance, load, friction):
    return score_treasury_intermediation(
        balance_sheet_adjustment_z=balance,
        intermediation_load_z=load,
        settlement_friction_z=friction,
    )


def test_intermediation_normal():
    assert intermediation_score(0, 0, 0) == pytest.approx(0)


def test_intermediation_isolated_balance_sheet():
    assert intermediation_score(4, 0, 0) == pytest.approx(25)


def test_intermediation_isolated_settlement():
    assert intermediation_score(0, 0, 4) == pytest.approx(50)


def test_intermediation_two_elevated():
    assert intermediation_score(2, 2, 0) == pytest.approx(25)


def test_intermediation_all_elevated():
    assert intermediation_score(2, 2, 2) == pytest.approx(55)


def test_intermediation_all_strong():
    assert intermediation_score(3, 3, 3) == pytest.approx(88)


def test_intermediation_maximum():
    assert intermediation_score(4, 4, 4) == pytest.approx(100)


def test_intermediation_negative_load_and_friction():
    assert intermediation_score(
        0, -2, -1
    ) == pytest.approx(0)


def test_intermediation_monotonic():
    scores = [
        intermediation_score(2, 2, z)
        for z in (0, 1, 2, 3, 4, 5)
    ]

    assert scores == sorted(scores)


def test_intermediation_invalid_inputs():
    with pytest.raises(ValueError):
        intermediation_score(-1, 0, 0)

    with pytest.raises(ValueError):
        intermediation_score(0, float("nan"), 0)


from backend.scoring.factors import (
    score_treasury_market_activity,
)


def treasury_activity_score(supply, absorption):
    return score_treasury_market_activity(
        supply_z_52w=supply,
        absorption_z=absorption,
    )


def test_treasury_activity_normal():
    assert treasury_activity_score(0, 0) == pytest.approx(0)


def test_treasury_activity_supply_watch():
    assert treasury_activity_score(
        1.5, 0
    ) == pytest.approx(11.25)


def test_treasury_activity_supply_alone_capped():
    assert treasury_activity_score(
        5, 0
    ) == pytest.approx(25)


def test_treasury_activity_absorption_watch():
    assert treasury_activity_score(
        0, 1
    ) == pytest.approx(25)


def test_treasury_activity_absorption_warning():
    assert treasury_activity_score(
        0, 1.5
    ) == pytest.approx(50)


def test_treasury_activity_combined_warning():
    assert treasury_activity_score(
        1.5, 1
    ) == pytest.approx(30)


def test_treasury_activity_combined_critical():
    assert treasury_activity_score(
        2, 1.5
    ) == pytest.approx(60)


def test_treasury_activity_absorption_critical():
    assert treasury_activity_score(
        0, 2.5
    ) == pytest.approx(85)


def test_treasury_activity_both_extreme():
    assert treasury_activity_score(
        4, 4
    ) == pytest.approx(100)


def test_treasury_activity_negative_zscores():
    assert treasury_activity_score(
        -2, -1
    ) == pytest.approx(0)


def test_treasury_activity_monotonic_supply():
    scores = [
        treasury_activity_score(z, 1)
        for z in (0, 1, 1.5, 2, 3, 4)
    ]

    assert scores == sorted(scores)


def test_treasury_activity_monotonic_absorption():
    scores = [
        treasury_activity_score(2, z)
        for z in (0, 1, 1.5, 2, 2.5, 3.5)
    ]

    assert scores == sorted(scores)


def test_treasury_activity_invalid_inputs():
    with pytest.raises(ValueError):
        treasury_activity_score(float("nan"), 0)

    with pytest.raises(ValueError):
        treasury_activity_score(0, float("inf"))
