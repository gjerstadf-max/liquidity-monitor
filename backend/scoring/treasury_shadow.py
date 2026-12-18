"""Treasury factor calculations consistent with frozen research."""

from bisect import bisect_left, bisect_right
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from functools import lru_cache
from statistics import mean, pstdev

from backend.scoring.factors import (
    score_treasury_intermediation,
    score_treasury_market_activity,
    interpolate,
    TREASURY_INTERMEDIATION_Z_ANCHORS,
)

VERSION = "treasury-shadow-v1"

START = date(2018, 4, 3)

CORE_SYMBOLS = (
    "pd_treasury_positions",
    "pd_treasury_transactions",
    "pd_treasury_borrowed",
    "pd_treasury_fails_receive",
    "pd_treasury_fails_deliver",
)

TERMS = {
    "4-Week", "6-Week", "8-Week",
    "13-Week", "17-Week", "26-Week", "52-Week",
}


def reporting_regime(day):

    if day >= date(2024, 7, 3):
        return "SBN2024"

    if day >= date(2022, 1, 5):
        return "SBN2022"

    if day >= date(2015, 1, 1):
        return "SBN2015"

    return "pre-SBN2015"


def zscore(current, values):

    values = [float(v) for v in values]

    if not values:
        raise RuntimeError("Empty reference distribution")

    sd = pstdev(values)

    return (float(current) - mean(values)) / sd if sd else 0.0


def change_z(values):

    if len(values) != 56:
        raise RuntimeError("Expected 56 weekly observations")

    changes = [
        float(values[i] - values[i - 4])
        for i in range(4, 56)
    ]

    return zscore(changes[-1], changes)


def calculate_treasury_intermediation(
    data,
    assessment,
    extra_delay_days=0,
):

    if extra_delay_days < 0:
        raise ValueError("Negative publication delay")

    cutoff = assessment - timedelta(
        days=9 + extra_delay_days
    )

    common = set.intersection(*(
        {
            d for d, value in data.get(symbol, {}).items()
            if value is not None and d <= cutoff
        }
        for symbol in CORE_SYMBOLS
    ))

    if not common:
        raise RuntimeError("No common dealer observations")

    anchor = max(common)

    window = [
        anchor - timedelta(weeks=i)
        for i in range(55, -1, -1)
    ]

    if not set(window) <= common:
        raise RuntimeError(
            "Incomplete 56-week dealer history"
        )

    age = (assessment - anchor).days

    p, t, b, fr, fd = [
        [Decimal(str(data[symbol][d])) for d in window]
        for symbol in CORE_SYMBOLS
    ]

    if any(
        not value.is_finite()
        for series in (p, t, b, fr, fd)
        for value in series
    ):
        raise ValueError("Nonfinite dealer observation")

    fails = [a + b for a, b in zip(fr, fd)]

    pz = change_z(p)
    tz = change_z(t)
    bz = change_z(b)
    fz = change_z(fails)
    flz = zscore(fails[-1], fails[-52:])

    balance_z = abs(pz)
    load_z = max(tz, bz)
    friction_z = max(fz, flz)

    balance, load, friction = [
        interpolate(
            max(0.0, z),
            TREASURY_INTERMEDIATION_Z_ANCHORS,
        )
        for z in (balance_z, load_z, friction_z)
    ]

    score = score_treasury_intermediation(
        balance_sheet_adjustment_z=balance_z,
        intermediation_load_z=load_z,
        settlement_friction_z=friction_z,
    )

    elevated = sum(
        z >= 2 for z in (
            balance_z, load_z, friction_z
        )
    )

    severity = (
        "Critical"
        if elevated == 3 and friction_z >= 3
        else "Warning" if elevated >= 2
        else "Watch" if elevated == 1
        else "Normal"
    )

    return {
        "version": VERSION,
        "score": score,
        "observation_date": anchor.isoformat(),
        "source_age_days": age,
        "operational_freshness_usable": age <= 14,
        "observations_used": 56,
        "regime": reporting_regime(anchor),
        "cross_regime_window": (
            len({reporting_regime(d) for d in window}) > 1
        ),
        "positions_change_z": pz,
        "transactions_change_z": tz,
        "borrowed_change_z": bz,
        "fails_change_z": fz,
        "fails_level_z": flz,
        "balance_z": balance_z,
        "load_z": load_z,
        "friction_z": friction_z,
        "balance_score": balance,
        "load_score": load,
        "friction_score": friction,
        "convergence": .10 * min(balance, load, friction),
        "severity": severity,
        "positions_billions": float(p[-1]),
        "transactions_billions": float(t[-1]),
        "borrowed_billions": float(b[-1]),
        "total_fails_billions": float(fails[-1]),
        "positions_change_4w": float(p[-1] - p[-5]),
        "fails_change_4w": float(fails[-1] - fails[-5]),
        "fails_to_transactions_ratio": (
            float(fails[-1] / t[-1])
            if t[-1] > 0 else None
        ),
        "extra_delay_days": extra_delay_days,
        "publication_calendar_verified": False,
        "exact_vintage_verified": False,
        "research_only": True,
    }


def day(value):
    return date.fromisoformat(str(value))


def weekly_dates(first, end):

    current = first + timedelta(
        days=(end.weekday() - first.weekday()) % 7
    )

    while current <= end:
        yield current
        current += timedelta(days=7)


def build_treasury_market_activity_model(records):

    records = sorted(
        records,
        key=lambda r: (
            day(r["auction_date"]), r["cusip"]
        ),
    )

    identities = [
        (r["cusip"], day(r["auction_date"]))
        for r in records
    ]

    if len(identities) != len(set(identities)):
        raise RuntimeError("Duplicate Treasury auction")

    supplies = sorted([
        (
            day(r["issue_date"]),
            float(r["offering_amount_dollars"]) / 1e9,
            bool(r["cash_management_bill"]),
        )
        for r in records
        if r["offering_amount_dollars"] is not None
        and day(r["issue_date"]) >= START
    ])

    issue_dates = [r[0] for r in supplies]

    @lru_cache(maxsize=None)
    def supply_at(d):

        lo = bisect_left(
            issue_dates, d - timedelta(days=27)
        )

        hi = bisect_right(issue_dates, d)

        return sum(r[1] for r in supplies[lo:hi])

    history = defaultdict(list)
    scored = []

    for r in records:

        if r["cash_management_bill"]:
            continue

        term = r["security_term"]

        if term not in TERMS:
            continue

        fields = (
            "competitive_accepted_dollars",
            "primary_dealer_accepted_dollars",
            "bid_to_cover_ratio",
            "offering_amount_dollars",
        )

        if any(r[f] is None for f in fields):
            continue

        competitive = float(
            r["competitive_accepted_dollars"]
        )

        offering = float(
            r["offering_amount_dollars"]
        ) / 1e9

        if competitive <= 0 or offering <= 0:
            continue

        btc = float(r["bid_to_cover_ratio"])

        dealer_share = (
            float(r["primary_dealer_accepted_dollars"])
            / competitive * 100
        )

        prior = history[term][-52:]

        if len(prior) >= 20:

            btc_z = zscore(
                btc, [p[0] for p in prior]
            )

            dealer_z = zscore(
                dealer_share, [p[1] for p in prior]
            )

            scored.append((
                day(r["auction_date"]),
                offering,
                (-btc_z + dealer_z) / 2,
            ))

        history[term].append((btc, dealer_share))

    if not scored:
        raise RuntimeError("No scored Treasury auctions")

    auction_dates = [r[0] for r in scored]

    @lru_cache(maxsize=None)
    def absorption_at(d):

        lo = bisect_left(
            auction_dates, d - timedelta(days=27)
        )

        # Consistent morning cutoff.
        hi = bisect_left(auction_dates, d)

        selected = scored[lo:hi]

        amount = sum(r[1] for r in selected)

        if amount <= 0:
            return None, 0, 0.0

        pressure = (
            sum(r[1] * r[2] for r in selected)
            / amount
        )

        return pressure, len(selected), amount

    first_absorption = (
        scored[0][0] + timedelta(days=27)
    )

    def calculate(d):

        gross = supply_at(d)

        supply_history = [
            supply_at(s)
            for s in weekly_dates(
                START + timedelta(days=27), d
            )
        ][-52:]

        supply_z = zscore(gross, supply_history)

        pressure, count, amount = absorption_at(d)

        if pressure is None:
            raise RuntimeError(f"No absorption data: {d}")

        absorption_history = []

        for s in weekly_dates(first_absorption, d):

            p, _, _ = absorption_at(s)

            if p is not None:
                absorption_history.append(p)

        absorption_z = zscore(
            pressure, absorption_history
        )

        score = score_treasury_market_activity(
            supply_z_52w=supply_z,
            absorption_z=absorption_z,
        )

        lo = bisect_left(
            issue_dates, d - timedelta(days=27)
        )

        hi = bisect_right(issue_dates, d)

        current_supply = supplies[lo:hi]

        latest_issue = (
            max(r[0] for r in current_supply)
            if current_supply else None
        )

        eligible_dates = [
            a for a in auction_dates
            if d - timedelta(days=27) <= a < d
        ]

        latest_auction = max(
            eligible_dates, default=None
        )

        missing_recent_results = [
            r["cusip"] for r in records
            if d - timedelta(days=27)
               <= day(r["auction_date"]) < d
            and not r["cash_management_bill"]
            and r["security_term"] in TERMS
            and not r.get("results_populated", True)
        ]

        supply_fresh = (
            latest_issue is not None
            and (d - latest_issue).days <= 7
        )

        auction_fresh = (
            latest_auction is not None
            and (d - latest_auction).days <= 7
        )

        usable = (
            supply_fresh
            and auction_fresh
            and count >= 12
            and not missing_recent_results
            and len(supply_history) == 52
        )

        severity = (
            "Critical"
            if absorption_z >= 2.5 or (
                supply_z >= 2 and absorption_z >= 1.5
            )
            else "Warning"
            if absorption_z >= 1.5 or (
                supply_z >= 1.5 and absorption_z >= 1
            )
            else "Watch"
            if supply_z >= 1.5 or absorption_z >= 1
            else "Normal"
        )

        return {
            "version": VERSION,
            "score": score,
            "observation_date": d.isoformat(),
            "gross_supply_billions": gross,
            "regular_supply_billions": sum(
                r[1] for r in current_supply if not r[2]
            ),
            "cmb_supply_billions": sum(
                r[1] for r in current_supply if r[2]
            ),
            "supply_z": supply_z,
            "absorption_pressure": pressure,
            "absorption_z": absorption_z,
            "auctions_used": count,
            "auction_offering_billions": amount,
            "supply_reference_weeks": len(supply_history),
            "absorption_reference_weeks": len(
                absorption_history
            ),
            "latest_supply_issue_date": (
                latest_issue.isoformat()
                if latest_issue else None
            ),
            "latest_absorption_auction_date": (
                latest_auction.isoformat()
                if latest_auction else None
            ),
            "severity": severity,
            "operational_freshness_usable": usable,
            "missing_recent_results": missing_recent_results,
            "auction_vintage_verified": False,
            "announcement_vintage_verified": False,
            "research_only": True,
        }

    return calculate
