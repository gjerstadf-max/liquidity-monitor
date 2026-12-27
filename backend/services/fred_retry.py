"""Bounded retries for transient FRED provider failures."""

import re
import time

import httpx


TRANSIENT_STATUS = {
    408, 429, 500, 502, 503, 504
}


def refresh_fred_with_retry(
    refresher,
    sleep=time.sleep,
):

    delays = (10, 30)

    for attempt in range(3):

        retry_after = 0

        try:

            return refresher()

        except httpx.HTTPStatusError as exc:

            status = exc.response.status_code

            series = exc.request.url.params.get(
                "series_id", "unknown"
            )

            if not re.fullmatch(
                r"[A-Za-z0-9_.-]{1,100}", series
            ):
                series = "unknown"

            message = (
                f"FRED HTTP {status}; "
                f"series={series}"
            )

            retryable = status in TRANSIENT_STATUS

            header = exc.response.headers.get(
                "Retry-After", ""
            )

            if header.isdigit():

                retry_after = int(header)

                if retry_after > 60:
                    retryable = False

        except (
            httpx.TimeoutException,
            httpx.NetworkError,
        ) as exc:

            message = (
                f"FRED network failure: "
                f"{type(exc).__name__}"
            )

            retryable = True

        print(
            f"{message}; attempt {attempt + 1}/3"
        )

        if not retryable or attempt == 2:

            # Do not expose URLs containing API keys.
            raise RuntimeError(message) from None

        delay = max(delays[attempt], retry_after)

        print(f"Retrying FRED provider in {delay}s")

        sleep(delay)
