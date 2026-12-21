from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from backend.services.reference_rate_calendar import (
    is_reference_rate_business_day,
    reference_rate_publication,
    expected_common_dates,
)

ET = ZoneInfo("America/New_York")


@pytest.mark.parametrize(
    "day,secured,unsecured",
    [
        (date(2026, 12, 24), True, True),
        (date(2026, 12, 25), False, False),
        (date(2026, 12, 31), True, True),
        (date(2027, 1, 1), False, False),
        (date(2027, 3, 26), False, True),
        (date(2027, 6, 18), False, True),
        (date(2027, 7, 5), False, False),
        (date(2027, 12, 24), False, True),
        (date(2027, 12, 31), True, True),
    ],
)
def test_market_calendar(day, secured, unsecured):

    for symbol in ("sofr", "bgcr", "tgcr"):

        assert is_reference_rate_business_day(
            symbol, day
        ) == secured

    for symbol in ("effr", "obfr"):

        assert is_reference_rate_business_day(
            symbol, day
        ) == unsecured


def test_december_21_morning():

    assessment = datetime(
        2026, 12, 21, 9, 15, tzinfo=ET
    )

    assert expected_common_dates(
        assessment, count=1
    ) == [date(2026, 12, 18)]


def test_before_unsecured_cutoff():

    assessment = datetime(
        2026, 12, 21, 9, 14, tzinfo=ET
    )

    assert expected_common_dates(
        assessment, count=1
    ) == [date(2026, 12, 17)]


def test_christmas_publication():

    assert reference_rate_publication(
        "sofr", date(2026, 12, 24)
    ) == datetime(
        2026, 12, 28, 8, 15, tzinfo=ET
    )


def test_new_year_publication():

    assert reference_rate_publication(
        "effr", date(2026, 12, 31)
    ) == datetime(
        2027, 1, 4, 9, 15, tzinfo=ET
    )


def test_juneteenth_publication_difference():

    observation = date(2027, 6, 17)

    assert reference_rate_publication(
        "sofr", observation
    ) == datetime(
        2027, 6, 21, 8, 15, tzinfo=ET
    )

    assert reference_rate_publication(
        "effr", observation
    ) == datetime(
        2027, 6, 18, 9, 15, tzinfo=ET
    )


def test_juneteenth_common_anchor():

    assessment = datetime(
        2027, 6, 21, 9, 15, tzinfo=ET
    )

    assert expected_common_dates(
        assessment, count=1
    ) == [date(2027, 6, 17)]


def test_calendar_expiry():

    with pytest.raises(ValueError):

        expected_common_dates(
            datetime(
                2028, 1, 3, 9, 15, tzinfo=ET
            ),
            count=1,
        )
