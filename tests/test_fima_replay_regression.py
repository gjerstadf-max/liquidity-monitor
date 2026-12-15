from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest

from backend.metrics import funding
from backend.metrics import global_dollar_funding as gd
from backend.scoring import service


def test_funding_remains_independent_of_global_dollar(monkeypatch):
    """Funding must not reference swap_date or fima_date."""

    monkeypatch.setattr(
        funding,
        "funding_spread_statistics",
        lambda as_of_date: SimpleNamespace(
            current_spread_bp=3.0,
            zscore_60d=0.0,
            observation_date=date(2026, 11, 19),
        ),
    )

    result = service._funding(date(2026, 11, 20))

    assert result.score == pytest.approx(25.0)
    assert result.source_dates == {
        "funding": date(2026, 11, 19)
    }


def test_pre_fima_replay_uses_swaps_only(monkeypatch):
    """No FIMA observation may be fabricated before launch."""

    def vintage_loader(symbol, vintage_date):
        assert vintage_date == date(2020, 3, 26)
        assert symbol == "central_bank_liquidity_swaps"

        return [
            (date(2020, 3, 25), Decimal("206.051"))
        ]

    def forbidden_current_loader(symbol):
        raise AssertionError(
            f"Unexpected current-data fallback: {symbol}"
        )

    monkeypatch.setattr(
        gd, "_load_vintage_series", vintage_loader
    )
    monkeypatch.setattr(
        gd, "_load_series", forbidden_current_loader
    )

    stats = gd.global_dollar_funding_statistics(
        as_of_date=date(2020, 3, 27)
    )

    assert stats.fima_date is None
    assert stats.fima_repo_billions == Decimal("0")

    result = service._global_dollar_funding(
        date(2020, 3, 27)
    )

    assert result.source_dates == {
        "swaps": date(2020, 3, 25)
    }


def test_post_launch_replay_uses_exact_fima_vintage(
    monkeypatch,
):
    """March 2023 must use its historical FIMA snapshot."""

    def vintage_loader(symbol, vintage_date):
        assert vintage_date == date(2023, 3, 26)

        if symbol == "central_bank_liquidity_swaps":
            return [
                (date(2023, 3, 22), Decimal("0.587"))
            ]

        if symbol == "fima_repo":
            return [
                (date(2023, 3, 22), Decimal("60"))
            ]

        raise AssertionError(f"Unexpected symbol: {symbol}")

    def forbidden_current_loader(symbol):
        raise AssertionError(
            f"Unexpected current-data fallback: {symbol}"
        )

    monkeypatch.setattr(
        gd, "_load_vintage_series", vintage_loader
    )
    monkeypatch.setattr(
        gd, "_load_series", forbidden_current_loader
    )

    result = service._global_dollar_funding(
        date(2023, 3, 27)
    )

    assert result.source_dates == {
        "swaps": date(2023, 3, 22),
        "fima": date(2023, 3, 22),
    }

    assert result.score == pytest.approx(16.4675)


def test_missing_fima_vintage_does_not_fallback(
    monkeypatch,
):
    """A missing post-launch vintage cannot use current data."""

    def vintage_loader(symbol, vintage_date):
        if symbol == "central_bank_liquidity_swaps":
            return [
                (date(2023, 3, 22), Decimal("0.587"))
            ]

        raise RuntimeError(
            "No historical FIMA vintage available"
        )

    def forbidden_current_loader(symbol):
        raise AssertionError(
            "Current observations must not be used"
        )

    monkeypatch.setattr(
        gd, "_load_vintage_series", vintage_loader
    )
    monkeypatch.setattr(
        gd, "_load_series", forbidden_current_loader
    )

    with pytest.raises(
        RuntimeError,
        match="No historical FIMA vintage",
    ):
        gd.global_dollar_funding_statistics(
            as_of_date=date(2023, 3, 27)
        )
