from datetime import datetime, date, timedelta
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from backend.services import market_data_refresh as refresh


FIXED_DATE = date(2026, 12, 18)


class FixedDateTime(datetime):

    @classmethod
    def now(cls, tz=None):
        return cls(2026, 12, 18, 12, 0, tzinfo=tz)


def make_auctions(latest_age, count):

    term = next(iter(refresh.REGULAR_BILL_TERMS))

    return [
        SimpleNamespace(
            auction_date=FIXED_DATE - timedelta(
                days=latest_age + i
            ),
            security_term=term,
            cash_management_bill=False,
            bid_to_cover_ratio=2.5,
            competitive_accepted_dollars=80_000_000_000,
            primary_dealer_accepted_dollars=10_000_000_000,
            competitive_bidder_reconciles=True,
            offering_amount_dollars=80_000_000_000,
        )
        for i in range(count)
    ]


@pytest.mark.parametrize(
    "latest_age,count",
    [
        (8, 12),    # Stale observations
        (2, 11),    # Insufficient coverage
        (2, 0),     # Missing observations
    ],
)
def test_incomplete_refresh_does_not_store(
    monkeypatch, latest_age, count
):

    monkeypatch.setattr(
        refresh, "datetime", FixedDateTime
    )

    monkeypatch.setattr(
        refresh,
        "fetch_treasury_direct_bill_auctions",
        Mock(return_value=make_auctions(
            latest_age, count
        )),
    )

    store = Mock()

    monkeypatch.setattr(
        refresh, "store_treasury_auctions", store
    )

    with pytest.raises(
        RuntimeError, match="coverage failed"
    ):
        refresh.refresh_treasury_auctions()

    store.assert_not_called()


@pytest.mark.parametrize("latest_age", [2, 7])
def test_adequate_refresh_passes_coverage(
    monkeypatch, latest_age
):

    auctions = make_auctions(latest_age, 12)

    monkeypatch.setattr(
        refresh, "datetime", FixedDateTime
    )

    monkeypatch.setattr(
        refresh,
        "fetch_treasury_direct_bill_auctions",
        Mock(return_value=auctions),
    )

    store = Mock(return_value=SimpleNamespace(
        received=12,
        inserted=12,
        updated=0,
        skipped=0,
        latest_auction_date=auctions[0].auction_date,
    ))

    monkeypatch.setattr(
        refresh, "store_treasury_auctions", store
    )

    result = refresh.refresh_treasury_auctions()

    assert result.received == 12
    assert result.inserted == 12

    store.assert_called_once_with(
        auctions, fill_missing_only=True
    )
