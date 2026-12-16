"""Strict point-in-time access to stored historical observations."""

from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select

from backend.database.models import (
    Indicator,
    ObservationVintage,
)


def load_exact_vintage_series(
    session,
    symbol: str,
    as_of_date: date,
    *,
    allow_effective_on_assessment: bool = False,
) -> list[tuple[date, Decimal]]:
    """
    Load an exact historical snapshot.

    Ordinary realized observations must not be dated
    after the vintage cutoff.

    Administered rates may be effective on the
    assessment date if known in the requested vintage.

    No fallback to current observations is permitted.
    """

    vintage_date = as_of_date - timedelta(days=1)

    observation_cutoff = (
        as_of_date
        if allow_effective_on_assessment
        else vintage_date
    )

    indicator_id = session.scalar(
        select(Indicator.id).where(
            Indicator.symbol == symbol
        )
    )

    if indicator_id is None:
        raise RuntimeError(
            f"Indicator not found: {symbol}"
        )

    rows = session.execute(
        select(
            ObservationVintage.observation_date,
            ObservationVintage.value,
        )
        .where(
            ObservationVintage.indicator_id
            == indicator_id,
            ObservationVintage.vintage_date
            == vintage_date,
            ObservationVintage.observation_date
            <= observation_cutoff,
        )
        .order_by(
            ObservationVintage.observation_date.desc()
        )
    ).all()

    if not rows:
        raise RuntimeError(
            f"No exact vintage for {symbol} "
            f"at {vintage_date}"
        )

    return [
        (day, Decimal(value))
        for day, value in rows
    ]
