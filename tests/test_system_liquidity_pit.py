from datetime import date, timedelta
from decimal import Decimal

import pytest

from sqlalchemy import create_engine, select, delete
from sqlalchemy.orm import Session

from backend.database.models import (
    Base,
    DataSource,
    Indicator,
    Observation,
    ObservationVintage,
)

from backend.services.point_in_time import (
    load_exact_vintage_series,
)

from backend.scoring.system_liquidity_pit import (
    calculate_pit_system_liquidity,
)


REPLAY = date(2023, 3, 10)
VINTAGE = date(2023, 3, 9)
ANCHOR = date(2023, 3, 8)


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)

    with Session(engine) as session:

        source = DataSource(
            name="Test source",
            short_name="TEST",
        )

        session.add(source)
        session.flush()

        ids = {}

        for symbol in (
            "reserve_balances",
            "on_rrp",
            "tga",
            "tga_weekly_average",
            "ioer",
        ):
            indicator = Indicator(
                symbol=symbol,
                name=symbol,
                category="Test",
                frequency="Weekly",
                units=(
                    "Percent" if symbol == "ioer"
                    else "USD Billions"
                ),
                source_id=source.id,
            )

            session.add(indicator)
            session.flush()
            ids[symbol] = indicator.id

        # Create 52 consecutive weekly observations.
        for i in range(52):

            day = ANCHOR - timedelta(weeks=i)

            values = {
                "reserve_balances": 3000 + 10 * i,
                "on_rrp": 100,
                "tga": 200 - 2 * i,
                "tga_weekly_average": 300 - 5 * i,
            }

            for symbol, value in values.items():

                session.add(
                    ObservationVintage(
                        indicator_id=ids[symbol],
                        observation_date=day,
                        vintage_date=VINTAGE,
                        value=Decimal(value),
                    )
                )

        session.commit()

        yield session, ids

    engine.dispose()


def test_complete_pit_calculation(db):
    session, ids = db

    result = calculate_pit_system_liquidity(
        session, REPLAY
    )

    assert result["observations_used"] == 52
    assert result["observation_date"] == str(ANCHOR)
    assert result["vintage_date"] == str(VINTAGE)

    buffer = result["buffer"]
    legacy = result["legacy"]

    assert buffer["current_billions"] == 3100
    assert buffer["change_4w_billions"] == -40
    assert buffer["change_13w_billions"] == -130

    assert legacy["current_billions"] == 2900
    assert legacy["change_4w_billions"] == -48
    assert legacy["change_13w_billions"] == -156

    assert buffer["percentile_52w"] == pytest.approx(
        100 / 52
    )

    cash = result["treasury_cash_flow"]

    assert cash["available"] is True
    assert cash["joint_4w_billions"] == 20
    assert cash["joint_13w_billions"] == 65
    assert cash["cash_flow_flag"] is False


def test_exact_vintage_excludes_later_revisions(db):
    session, ids = db

    session.add(
        ObservationVintage(
            indicator_id=ids["reserve_balances"],
            observation_date=ANCHOR,
            vintage_date=REPLAY,
            value=Decimal("9999"),
        )
    )
    session.commit()

    rows = dict(
        load_exact_vintage_series(
            session,
            "reserve_balances",
            REPLAY,
        )
    )

    assert rows[ANCHOR] == Decimal("3000")


def test_missing_vintage_never_uses_current_data(db):
    session, ids = db

    session.add(
        Observation(
            indicator_id=ids["reserve_balances"],
            observation_date=ANCHOR,
            value=Decimal("9999"),
        )
    )
    session.commit()

    with pytest.raises(RuntimeError, match="No exact vintage"):
        load_exact_vintage_series(
            session,
            "reserve_balances",
            REPLAY + timedelta(days=1),
        )


def test_administered_rate_effective_date(db):
    session, ids = db

    for day in (
        VINTAGE,
        REPLAY,
        REPLAY + timedelta(days=1),
    ):
        session.add(
            ObservationVintage(
                indicator_id=ids["ioer"],
                observation_date=day,
                vintage_date=VINTAGE,
                value=Decimal("4.65"),
            )
        )

    session.commit()

    realized = dict(
        load_exact_vintage_series(
            session, "ioer", REPLAY
        )
    )

    administered = dict(
        load_exact_vintage_series(
            session,
            "ioer",
            REPLAY,
            allow_effective_on_assessment=True,
        )
    )

    assert REPLAY not in realized
    assert REPLAY in administered

    assert (
        REPLAY + timedelta(days=1)
        not in administered
    )


@pytest.mark.parametrize(
    "symbol",
    [
        "reserve_balances",
        "tga",
    ],
)
def test_missing_weekly_input_rejected(db, symbol):
    session, ids = db

    session.execute(
        delete(ObservationVintage).where(
            ObservationVintage.indicator_id
            == ids[symbol],
            ObservationVintage.observation_date
            == ANCHOR - timedelta(weeks=4),
            ObservationVintage.vintage_date
            == VINTAGE,
        )
    )

    session.commit()

    with pytest.raises(RuntimeError):
        calculate_pit_system_liquidity(
            session, REPLAY
        )


def test_stale_rrp_rejected(db):
    session, ids = db

    session.execute(
        delete(ObservationVintage).where(
            ObservationVintage.indicator_id
            == ids["on_rrp"],
            ObservationVintage.observation_date
            == ANCHOR,
        )
    )

    session.commit()

    with pytest.raises(RuntimeError, match="Stale ON RRP"):
        calculate_pit_system_liquidity(
            session, REPLAY
        )


def test_recent_rrp_matching_allowed(db):
    session, ids = db

    session.execute(
        delete(ObservationVintage).where(
            ObservationVintage.indicator_id
            == ids["on_rrp"],
            ObservationVintage.observation_date
            == ANCHOR,
        )
    )

    session.add(
        ObservationVintage(
            indicator_id=ids["on_rrp"],
            observation_date=ANCHOR - timedelta(days=1),
            vintage_date=VINTAGE,
            value=Decimal("125"),
        )
    )

    session.commit()

    result = calculate_pit_system_liquidity(
        session, REPLAY
    )

    assert result["buffer"]["current_billions"] == 3125


@pytest.mark.parametrize("remove_all", [False, True])
def test_missing_cash_flow_does_not_block_scores(
    db, remove_all
):
    session, ids = db

    baseline = calculate_pit_system_liquidity(
        session, REPLAY
    )

    statement = delete(ObservationVintage).where(
        ObservationVintage.indicator_id
        == ids["tga_weekly_average"],
        ObservationVintage.vintage_date
        == VINTAGE,
    )

    if not remove_all:
        statement = statement.where(
            ObservationVintage.observation_date
            == ANCHOR - timedelta(weeks=4)
        )

    session.execute(statement)
    session.commit()

    result = calculate_pit_system_liquidity(
        session, REPLAY
    )

    assert result["legacy"] == baseline["legacy"]
    assert result["buffer"] == baseline["buffer"]

    cash = result["treasury_cash_flow"]

    assert cash["available"] is False
    assert cash["cash_flow_flag"] is None
