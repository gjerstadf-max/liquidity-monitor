"""Research-only historical reference-rate publication calendars."""

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from backend.services.freshness import is_fed_business_day


ET = ZoneInfo("America/New_York")

CALENDAR_START = date(2018, 4, 2)
CALENDAR_END = date(2027, 12, 31)

CALENDAR_VERSION = "nyfed-reference-rates-2018-2027-v3"

# Additional repo closures relative to the Fed calendar.
# Reconciled against the official NY Fed historical series.

REPO_EXTRA_CLOSURES = frozenset({

    # National day of mourning.
    date(2018, 12, 5),

    # Good Friday.
    date(2019, 4, 19),
    date(2020, 4, 10),
    date(2021, 4, 2),
    date(2022, 4, 15),
    date(2023, 4, 7),
    date(2024, 3, 29),
    date(2025, 4, 18),
    date(2026, 4, 3),

    # Additional observed market holidays.
    date(2020, 7, 3),
    date(2021, 12, 24),
    date(2026, 7, 3),

    # 2027 scheduled repo-market closures.
    # Subject to subsequent NY Fed announcements.
    date(2027, 3, 26),   # Good Friday
    date(2027, 6, 18),   # Juneteenth observed
    date(2027, 12, 24),  # Christmas observed
})

SECURED = frozenset({"sofr", "bgcr", "tgcr"})
UNSECURED = frozenset({"effr", "obfr"})

# Research conventions, not actual recorded release timestamps.
# Allow 15 minutes after normal publication.

SECURED_CUTOFF = time(8, 15)
UNSECURED_CUTOFF = time(9, 15)


def _validate_date(day):

    if not CALENDAR_START <= day <= CALENDAR_END:
        raise ValueError(
            f"Date outside verified calendar: {day}"
        )


def is_reference_rate_business_day(symbol, day):

    _validate_date(day)

    symbol = symbol.lower()

    if symbol in SECURED:
        return (
            is_fed_business_day(day)
            and day not in REPO_EXTRA_CLOSURES
        )

    if symbol in UNSECURED:
        return is_fed_business_day(day)

    raise ValueError(f"Unsupported rate: {symbol}")


def reference_rate_publication(symbol, observation_date):

    symbol = symbol.lower()

    if not is_reference_rate_business_day(
        symbol, observation_date
    ):
        raise ValueError(
            f"{symbol}: invalid observation date "
            f"{observation_date}"
        )

    publication_date = (
        observation_date + timedelta(days=1)
    )

    while not is_reference_rate_business_day(
        symbol, publication_date
    ):
        publication_date += timedelta(days=1)

    cutoff = (
        SECURED_CUTOFF
        if symbol in SECURED
        else UNSECURED_CUTOFF
    )

    return datetime.combine(
        publication_date, cutoff, tzinfo=ET
    )


def expected_common_dates(
    assessment_time,
    count=60,
    symbols=("sofr", "effr"),
):

    if assessment_time.tzinfo is None:
        raise ValueError(
            "Assessment timestamp must be timezone-aware"
        )

    if count < 1:
        raise ValueError("Count must be positive")

    if not symbols:
        raise ValueError("At least one rate is required")

    assessment_time = assessment_time.astimezone(ET)

    _validate_date(assessment_time.date())

    candidate = (
        assessment_time.date() - timedelta(days=1)
    )

    dates = []

    while len(dates) < count:

        if candidate < CALENDAR_START:
            raise RuntimeError(
                "Insufficient verified calendar history"
            )

        if all(
            is_reference_rate_business_day(symbol, candidate)
            for symbol in symbols
        ):

            if all(
                reference_rate_publication(
                    symbol, candidate
                ) <= assessment_time
                for symbol in symbols
            ):
                dates.append(candidate)

        candidate -= timedelta(days=1)

    return dates
