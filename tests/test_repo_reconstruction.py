from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from backend.scoring.repo_reconstruction import (
    calculate_repo_reconstruction,
)

ET = ZoneInfo("America/New_York")


def sample(day):

    values = {
        "sofr": "2.20",
        "obfr": "2.10",
        "tgcr": "2.17",
        "bgcr": "2.18",
        "sofr_p25": "2.15",
        "sofr_p75": "2.25",
        "sofr_p99": "2.50",
    }

    return {
        symbol: {day: Decimal(value)}
        for symbol, value in values.items()
    }


def test_repo_score_without_diagnostics():

    day = date(2019, 9, 12)

    result = calculate_repo_reconstruction(
        sample(day),
        datetime(2019, 9, 13, 9, 15, tzinfo=ET),
    )

    assert result["observation_date"] == day
    assert result["funding_dimension"] == 45
    assert result["segmentation_dimension"] == 45
    assert result["dispersion_dimension"] == 45
    assert result["score"] == pytest.approx(49.5)

    assert not result["intraday_vintage_verified"]


@pytest.mark.parametrize(
    "assessment,anchor",
    [
        (
            datetime(2019, 9, 13, 9, 0, tzinfo=ET),
            date(2019, 9, 11),
        ),
        (
            datetime(2020, 4, 10, 9, 15, tzinfo=ET),
            date(2020, 4, 8),
        ),
        (
            datetime(2022, 11, 11, 9, 15, tzinfo=ET),
            date(2022, 11, 9),
        ),
    ],
)
def test_repo_publication_calendar(assessment, anchor):

    result = calculate_repo_reconstruction(
        sample(anchor),
        assessment,
    )

    assert result["observation_date"] == anchor


@pytest.mark.parametrize(
    "assessment,anchor,older",
    [
        (
            datetime(2019, 6, 3, 9, 15, tzinfo=ET),
            date(2019, 5, 31),
            date(2019, 5, 30),
        ),
        (
            datetime(2021, 8, 6, 9, 15, tzinfo=ET),
            date(2021, 8, 5),
            date(2021, 8, 4),
        ),
    ],
)
def test_missing_percentiles_no_fallback(
    assessment, anchor, older
):

    data = sample(anchor)

    for symbol, values in sample(older).items():
        data[symbol].update(values)

    for symbol in (
        "sofr_p25", "sofr_p75", "sofr_p99"
    ):
        del data[symbol][anchor]

    with pytest.raises(
        RuntimeError,
        match="Missing expected repo observations",
    ):
        calculate_repo_reconstruction(
            data,
            assessment,
        )
