from datetime import date

import pytest

from backend.research.daily_shadow_context import (
    weekly_anchor,
    is_weekly_assessment,
)


@pytest.mark.parametrize(
    "day,expected",
    [
        (date(2026, 12, 21), date(2026, 12, 24)),
        (date(2026, 12, 24), date(2026, 12, 24)),
        (date(2026, 12, 28), date(2026, 12, 31)),
        (date(2027, 1, 4), date(2027, 1, 8)),
        (date(2027, 1, 7), date(2027, 1, 8)),
    ],
)
def test_weekly_anchor(day, expected):

    assert weekly_anchor(day) == expected


@pytest.mark.parametrize(
    "day,expected",
    [
        (date(2026, 12, 21), False),
        (date(2026, 12, 24), True),
        (date(2026, 12, 25), False),
        (date(2026, 12, 31), True),
        (date(2027, 1, 1), False),
        (date(2027, 1, 8), True),
    ],
)
def test_weekly_assessment(day, expected):

    assert is_weekly_assessment(day) == expected
