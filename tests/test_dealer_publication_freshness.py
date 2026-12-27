from datetime import date

import pytest

from backend.scoring.integrated_shadow import (
    expected_dealer_observation,
    dealer_publication_freshness,
)


@pytest.mark.parametrize(
    "assessment,expected",
    [
        (date(2026, 12, 23), date(2026, 12, 9)),
        (date(2026, 12, 24), date(2026, 12, 9)),
        (date(2026, 12, 28), date(2026, 12, 16)),
        (date(2026, 12, 31), date(2026, 12, 16)),
        (date(2027, 1, 4), date(2026, 12, 23)),
        (date(2027, 1, 7), date(2026, 12, 23)),
        (date(2027, 1, 8), date(2026, 12, 30)),
    ],
)
def test_expected_observation(assessment, expected):

    assert expected_dealer_observation(
        assessment
    ) == expected


def test_thursday_morning_valid():

    result = dealer_publication_freshness(
        date(2026, 12, 16),
        date(2026, 12, 31),
    )

    assert result["source_age_days"] == 15
    assert result["operational_freshness_usable"]


def test_missing_expected_release():

    result = dealer_publication_freshness(
        date(2026, 12, 9),
        date(2026, 12, 28),
    )

    assert not result["operational_freshness_usable"]


def test_future_observation_rejected():

    result = dealer_publication_freshness(
        date(2026, 12, 30),
        date(2026, 12, 28),
    )

    assert not result["operational_freshness_usable"]
