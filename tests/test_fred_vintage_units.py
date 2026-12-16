from datetime import date
from decimal import Decimal

import pytest

from backend.catalog.series import get_series
from backend.collectors import fred
from backend.services import provider_refresh

from backend.services.fred_vintage_units import (
    resolve_vintage_transform,
)


@pytest.mark.parametrize(
    "source,target,raw,expected",
    [
        (
            "Billions of U.S. Dollars",
            "USD Billions",
            "1457",
            "1457",
        ),
        (
            "Millions of U.S. Dollars",
            "USD Billions",
            "1457000",
            "1457",
        ),
        (
            "Billions of US Dollars",
            "USD Billions",
            "2229.623",
            "2229.623",
        ),
        (
            "Millions of U.S. Dollars",
            "USD Billions",
            "183581",
            "183.581",
        ),
        (
            "Percent",
            "Percent",
            "5.25",
            "5.25",
        ),
        (
            "USD",
            "USD Billions",
            "1000000000",
            "1",
        ),
    ],
)
def test_vintage_normalization(
    source, target, raw, expected
):
    transform = resolve_vintage_transform(
        source, target
    )

    result = provider_refresh.normalize_value(
        Decimal(raw),
        transform,
    )

    assert result == Decimal(expected)


@pytest.mark.parametrize(
    "source,target",
    [
        ("Index", "USD Billions"),
        ("Percent", "USD Billions"),
        ("Unknown", "Percent"),
        ("", "USD Billions"),
    ],
)
def test_invalid_units_rejected(source, target):
    with pytest.raises(ValueError):
        resolve_vintage_transform(source, target)


@pytest.mark.parametrize(
    "symbol,vintage,units,raw",
    [
        (
            "reserve_balances",
            date(2025, 11, 12),
            "Billions of U.S. Dollars",
            "1457",
        ),
        (
            "reserve_balances",
            date(2025, 11, 13),
            "Millions of U.S. Dollars",
            "1457000",
        ),
        (
            "tga_weekly_average",
            date(2025, 11, 12),
            "Billions of U.S. Dollars",
            "1457",
        ),
        (
            "tga_weekly_average",
            date(2025, 11, 13),
            "Millions of U.S. Dollars",
            "1457000",
        ),
    ],
)
def test_historical_refresh_uses_vintage_units(
    monkeypatch, symbol, vintage, units, raw
):
    definition = get_series(symbol)
    observation_date = date(2019, 9, 11)

    def fake_fetch(**kwargs):
        assert kwargs["vintage_date"] == vintage

        return [
            fred.FredObservation(
                series_id=definition.external_id,
                observation_date=observation_date,
                value=Decimal(raw),
            )
        ]

    def fake_metadata(series_id, vintage_date):
        assert series_id == definition.external_id
        assert vintage_date == vintage
        return units

    def fake_store(**kwargs):
        return kwargs

    monkeypatch.setattr(
        provider_refresh,
        "fetch_fred_series",
        fake_fetch,
    )

    monkeypatch.setattr(
        fred,
        "fetch_fred_vintage_units",
        fake_metadata,
    )

    monkeypatch.setattr(
        provider_refresh,
        "store_vintage_values",
        fake_store,
    )

    result = provider_refresh.refresh_fred_vintage_series(
        definition=definition,
        vintage_date=vintage,
    )

    assert result["vintage_date"] == vintage

    assert result["values"] == [
        (observation_date, Decimal("1457"))
    ]


def test_missing_metadata_prevents_storage(monkeypatch):
    definition = get_series("reserve_balances")

    monkeypatch.setattr(
        provider_refresh,
        "fetch_fred_series",
        lambda **kwargs: [
            fred.FredObservation(
                "WRESBAL",
                date(2019, 9, 11),
                Decimal("1457"),
            )
        ],
    )

    def missing_metadata(**kwargs):
        raise RuntimeError("Metadata unavailable")

    def forbidden_store(**kwargs):
        pytest.fail("Unaudited data must not be stored")

    monkeypatch.setattr(
        fred,
        "fetch_fred_vintage_units",
        missing_metadata,
    )

    monkeypatch.setattr(
        provider_refresh,
        "store_vintage_values",
        forbidden_store,
    )

    with pytest.raises(
        RuntimeError,
        match="Metadata unavailable",
    ):
        provider_refresh.refresh_fred_vintage_series(
            definition=definition,
            vintage_date=date(2019, 9, 17),
        )


@pytest.mark.parametrize(
    "units,raw,expected",
    [
        ("Billions of Dollars", "1457", "1457"),
        ("Millions of Dollars", "1457000", "1457"),
    ],
)
def test_legacy_dollar_unit_labels(units, raw, expected):
    transform = resolve_vintage_transform(
        units, "USD Billions"
    )

    assert provider_refresh.normalize_value(
        Decimal(raw), transform
    ) == Decimal(expected)
