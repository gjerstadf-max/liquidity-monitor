import httpx
import pytest

from backend.services.fred_retry import (
    refresh_fred_with_retry,
)


def http_error(status):

    request = httpx.Request(
        "GET",
        "https://example.com",
        params={
            "series_id": "WDTGAL",
            "api_key": "TEST_SECRET",
        },
    )

    response = httpx.Response(
        status,
        request=request,
    )

    return httpx.HTTPStatusError(
        "Test error",
        request=request,
        response=response,
    )


def test_transient_failure_recovers():

    calls = []
    delays = []

    def refresh():

        calls.append(1)

        if len(calls) < 3:
            raise http_error(503)

        return "complete"

    assert refresh_fred_with_retry(
        refresh, sleep=delays.append
    ) == "complete"

    assert len(calls) == 3
    assert delays == [10, 30]


def test_permanent_failure_not_retried():

    calls = []

    def refresh():
        calls.append(1)
        raise http_error(400)

    with pytest.raises(RuntimeError) as error:

        refresh_fred_with_retry(
            refresh, sleep=lambda _: None
        )

    assert len(calls) == 1
    assert "400" in str(error.value)
    assert "TEST_SECRET" not in str(error.value)


def test_retry_exhaustion():

    calls = []

    def refresh():
        calls.append(1)
        raise http_error(429)

    with pytest.raises(RuntimeError):

        refresh_fred_with_retry(
            refresh, sleep=lambda _: None
        )

    assert len(calls) == 3
