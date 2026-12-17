from datetime import date
from decimal import Decimal

import httpx
import pytest

from backend.collectors import nyfed


@pytest.mark.parametrize(
    "symbol",
    ["sofr", "tgcr", "bgcr"],
)
def test_history_returns_all_fields(monkeypatch, symbol):

    def handler(request):

        assert "type" not in request.url.params

        return httpx.Response(
            200,
            json={
                "refRates": [
                    {
                        "effectiveDate": "2025-11-14",
                        "type": symbol.upper(),
                        "percentRate": 3.95,
                        "percentPercentile1": 3.85,
                        "percentPercentile25": 3.92,
                        "percentPercentile75": 4.02,
                        "percentPercentile99": 4.05,
                        "volumeInBillions": 3195,
                    },
                    {
                        "effectiveDate": "2025-11-13",
                        "type": symbol.upper(),
                        "percentRate": 3.96,
                        "percentPercentile1": "NA",
                        "percentPercentile25": "NA",
                        "percentPercentile75": "NA",
                        "percentPercentile99": "NA",
                        "volumeInBillions": 3100,
                    },
                ]
            },
        )

    original_client = httpx.Client

    def client_factory(*args, **kwargs):

        return original_client(
            *args,
            transport=httpx.MockTransport(handler),
            **kwargs,
        )

    monkeypatch.setattr(
        nyfed.httpx,
        "Client",
        client_factory,
    )

    rows = nyfed.fetch_reference_rate_history(
        indicator_id=symbol,
        start_date=date(2025, 11, 13),
        end_date=date(2025, 11, 14),
    )

    assert len(rows) == 2

    assert rows[0].rate == Decimal("3.95")
    assert rows[0].volume_billions == Decimal("3195")
    assert rows[0].percentile_25 == Decimal("3.92")
    assert rows[0].percentile_75 == Decimal("4.02")
    assert rows[0].percentile_99 == Decimal("4.05")

    assert rows[1].percentile_25 is None
    assert rows[1].percentile_75 is None
    assert rows[1].percentile_99 is None
    assert rows[1].volume_billions == Decimal("3100")
