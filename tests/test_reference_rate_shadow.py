from datetime import date, datetime
from decimal import Decimal
from copy import deepcopy
from zoneinfo import ZoneInfo

from backend.scoring.reference_rate_shadow import (
    calculate_reference_rate_shadow,
    REQUIRED_SYMBOLS,
)

from backend.services.reference_rate_calendar import (
    expected_common_dates,
)

ET = ZoneInfo("America/New_York")

CUTOFF = datetime(
    2026, 12, 18, 9, 15, tzinfo=ET
)


def sample_data():

    days = expected_common_dates(
        CUTOFF, count=60
    )

    data = {
        symbol: {
            day: Decimal("4.00")
            for day in days
        }
        for symbol in REQUIRED_SYMBOLS
    }

    for day in days:

        data["sofr"][day] = Decimal("4.02")
        data["sofr_p25"][day] = Decimal("3.98")
        data["sofr_p75"][day] = Decimal("4.06")
        data["sofr_p99"][day] = Decimal("4.10")

    return data


def test_complete_reference_rates():

    result = calculate_reference_rate_shadow(
        sample_data(), CUTOFF
    )

    assert result["complete"]

    funding = result["funding_conditions"]

    assert funding["observations_used"] == 60
    assert funding["spread_bp"] == 2.0
    assert funding["observation_date"] == date(
        2026, 12, 17
    )


def test_publication_cutoff():

    before = CUTOFF.replace(minute=14)

    assert expected_common_dates(
        before, count=1
    )[0] == date(2026, 12, 16)

    assert expected_common_dates(
        CUTOFF, count=1
    )[0] == date(2026, 12, 17)


def test_missing_latest_funding_observation():

    data = sample_data()

    del data["effr"][date(2026, 12, 17)]

    result = calculate_reference_rate_shadow(
        data, CUTOFF
    )

    assert not result["complete"]
    assert result["funding_conditions"]["score"] is None

    # EFFR is not required for numerical repo scoring.

    assert result["repo_market_pressure"]["available"]


def test_incomplete_funding_history():

    data = sample_data()

    oldest = min(data["effr"])

    del data["effr"][oldest]

    result = calculate_reference_rate_shadow(
        data, CUTOFF
    )

    assert not result["funding_conditions"]["available"]
    assert result["funding_conditions"]["score"] is None


def test_missing_repo_percentile():

    data = sample_data()

    del data["sofr_p99"][date(2026, 12, 17)]

    result = calculate_reference_rate_shadow(
        data, CUTOFF
    )

    assert result["funding_conditions"]["available"]
    assert not result["repo_market_pressure"]["available"]
    assert result["repo_market_pressure"]["score"] is None


def test_future_observations_do_not_change_scores():

    data = sample_data()

    baseline = calculate_reference_rate_shadow(
        data, CUTOFF
    )

    changed = deepcopy(data)

    for symbol in REQUIRED_SYMBOLS:

        changed[symbol][date(2026, 12, 18)] = (
            Decimal("99.00")
        )

    assert calculate_reference_rate_shadow(
        changed, CUTOFF
    ) == baseline


def test_calendar_boundary_preserved():

    outside = datetime(
        2026, 12, 21, 9, 15, tzinfo=ET
    )

    result = calculate_reference_rate_shadow(
        sample_data(), outside
    )

    assert not result["complete"]

    assert result["funding_conditions"]["score"] is None
    assert result["repo_market_pressure"]["score"] is None
