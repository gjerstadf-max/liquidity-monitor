"""Database-backed WTREGEN observations used by the unweighted v2 diagnostic.

The ordinary FRED provider refresh owns writing/normalizing this indicator.
No network access and no writes occur here. Keys are exact observation dates.
"""
from __future__ import annotations

from datetime import date
from typing import Iterable


def fetch_weekly_tga_values(dates: Iterable[date]) -> dict[str, float]:
    """Return available WTREGEN values (USD billions), never forward-filled.

    An absent indicator or unavailable observation must not be interpreted as 0.
    The diagnostic caller checks that all required dates were returned.
    """
    from backend.metrics import system_liquidity as sl

    requested = tuple(sorted(set(dates)))
    if not requested:
        return {}

    with sl.get_session() as session:
        indicator = session.scalar(
            sl.select(sl.Indicator).where(
                sl.Indicator.symbol == "tga_weekly_average"
            )
        )
        if indicator is None:
            raise RuntimeError(
                "WTREGEN indicator tga_weekly_average not initialized; "
                "run the local WTREGEN catalog/backfill step"
            )
        rows = session.scalars(
            sl.select(sl.Observation).where(
                sl.Observation.indicator_id == indicator.id,
                sl.Observation.observation_date.in_(requested),
            )
        ).all()

    result: dict[str, float] = {}
    for row in rows:
        value = float(row.value)
        if value < 0 or not __import__("math").isfinite(value):
            raise ValueError("Invalid WTREGEN value in database")
        result[row.observation_date.isoformat()] = value
    return result
