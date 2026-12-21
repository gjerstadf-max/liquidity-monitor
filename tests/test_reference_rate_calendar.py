from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from backend.services.reference_rate_calendar import (
    is_reference_rate_business_day,
    reference_rate_publication,
    expected_common_dates,
)

from backend.scoring.funding_reconstruction import (
    calculate_funding_reconstruction,
)


ET = ZoneInfo("America/New_York")


@pytest.mark.parametrize(
    "day",
    [
        date(2018, 12, 5),
        date(2019, 4, 19),
        date(2020, 4, 10),
        date(2020, 7, 3),
        date(2021, 12, 24),
        date(2026, 7, 3),
    ],
)
def test_repo_only_closures(day):

    assert not is_reference_rate_business_day(
        "sofr", day
    )

    assert is_reference_rate_business_day(
        "effr", day
    )


def test_carter_mourning_day_repo_open():

    day = date(2025, 1, 9)

    assert is_reference_rate_business_day("sofr", day)
    assert is_reference_rate_business_day("effr", day)


def test_good_friday_publication_delay():

    assert reference_rate_publication(
        "sofr", date(2020, 4, 9)
    ) == datetime(
        2020, 4, 13, 8, 15, tzinfo=ET
    )

    assert reference_rate_publication(
        "effr", date(2020, 4, 9)
    ) == datetime(
        2020, 4, 10, 9, 15, tzinfo=ET
    )


@pytest.mark.parametrize(
    "assessment,expected",
    [
        (
            datetime(2019, 9, 13, 9, 0, tzinfo=ET),
            date(2019, 9, 11),
        ),
        (
            datetime(2019, 9, 13, 9, 15, tzinfo=ET),
            date(2019, 9, 12),
        ),
        (
            datetime(2020, 4, 10, 9, 15, tzinfo=ET),
            date(2020, 4, 8),
        ),
        (
            datetime(2022, 11, 11, 9, 15, tzinfo=ET),
            date(2022, 11, 9),
        ),
        (
            datetime(2020, 4, 13, 9, 0, tzinfo=ET),
            date(2020, 4, 9),
        ),
    ],
)
def test_expected_funding_anchor(assessment, expected):

    assert expected_common_dates(
        assessment, count=1
    ) == [expected]


def test_complete_funding_window():

    assessment = datetime(
        2019, 9, 13, 9, 15, tzinfo=ET
    )

    dates = expected_common_dates(assessment)

    sofr = {
        day: Decimal("2.15")
        for day in dates
    }

    effr = {
        day: Decimal("2.10")
        for day in dates
    }

    result = calculate_funding_reconstruction(
        sofr, effr, assessment
    )

    assert result["observations_used"] == 60
    assert result["spread_bp"] == pytest.approx(5)
    assert result["score"] == pytest.approx(41.6666667)

    assert result["information_quality"] == (
        "publication_adjusted"
    )

    assert not result["intraday_vintage_verified"]


def test_missing_observation_fails_closed():

    assessment = datetime(
        2019, 9, 13, 9, 15, tzinfo=ET
    )

    dates = expected_common_dates(
        assessment, count=61
    )

    sofr = {
        day: Decimal("2.15")
        for day in dates
    }

    effr = {
        day: Decimal("2.10")
        for day in dates
    }

    del sofr[dates[25]]

    with pytest.raises(
        RuntimeError,
        match="Missing expected funding observations",
    ):
        calculate_funding_reconstruction(
            sofr, effr, assessment
        )


def test_calendar_does_not_extrapolate():
    from datetime import timedelta
    from backend.services.reference_rate_calendar import (
        CALENDAR_END,
        is_reference_rate_business_day,
    )

    outside_calendar = CALENDAR_END + timedelta(days=1)

    for symbol in ("sofr", "effr", "obfr", "tgcr", "bgcr"):
        with pytest.raises(ValueError):
            is_reference_rate_business_day(
                symbol, outside_calendar
            )


def test_naive_timestamp_rejected():

    with pytest.raises(ValueError):
        expected_common_dates(
            datetime(2019, 9, 13, 9, 15)
        )
