"""Liquidity Pressure Score v2 shadow calculation.

Independent Model-D system liquidity signal (reserves + ON RRP), using the
existing, parameterized system_liquidity_history_metrics machinery.
All other seven scores, data freshness rules and weights are inherited from
v1. This module never mutates a global function or writes to a database.
The Treasury cash-flow diagnostic has ZERO composite weight.
"""
from __future__ import annotations

from dataclasses import replace
from datetime import date
from typing import Any

from backend.scoring.calibration_v1 import FACTOR_WEIGHTS, assess_pressure_v1
from backend.scoring.factors import score_system_liquidity
from backend.scoring.service import calculate_pressure_score
from backend.scoring.treasury_cash_flow_v2 import assess_treasury_cash_flow_v2

VERSION = "liquidity-pressure-v2.0-shadow"


def replace_system_factor(baseline: Any, new_score: float | None, *, error: str | None = None):
    """Recalculate the composite from eight factor inputs; do not rescale gaps.

    Requires original application's dataclass report/observation types.
    Does not mutate the v1 report or global service registry.
    """
    from backend.scoring.composite import calculate_liquidity_pressure_score

    observations = []
    scores = {}
    replaced = False
    for obs in baseline.observations:
        if obs.name == "System Liquidity":
            replaced = True
            if new_score is None:
                obs = replace(obs, score=None, observation_date=None,
                              source_dates={}, error=error or "v2 liquidity unavailable")
            else:
                obs = replace(obs, score=float(new_score), error=None)
        observations.append(obs)
        scores[obs.name] = obs.score
    if not replaced or set(scores) != set(FACTOR_WEIGHTS):
        raise ValueError("Unexpected factor registry; cannot publish v2")
    composite = calculate_liquidity_pressure_score(scores)
    return replace(baseline, observations=tuple(observations), composite=composite)


def calculate_model_d_report(as_of_date: date | None = None):
    """Calculate v2 with the seven-factor live path and explicit D liquidity.

    Inherits v1's factor source-date freshness validation. If the original
    system factor is stale/unavailable, v2 cannot bypass that condition.
    """
    from backend.metrics.system_liquidity import system_liquidity_history_metrics

    baseline = calculate_pressure_score(as_of_date=as_of_date, strict=False)
    original = next((o for o in baseline.observations
                     if o.name == "System Liquidity"), None)
    if original is None:
        raise RuntimeError("System Liquidity factor absent")
    if original.score is None:
        return baseline, replace_system_factor(
            baseline, None, error=original.error or "Original liquidity source unavailable"
        )
    try:
        stats = system_liquidity_history_metrics(
            as_of_date=as_of_date, proxy_variant="buffer"
        )
        if stats.observation_date != original.observation_date:
            raise RuntimeError(
                "v2 observation anchor differs from validated v1 anchor: "
                f"{stats.observation_date} vs {original.observation_date}"
            )
        score = score_system_liquidity(
            float(stats.percentile_52_week),
            float(stats.four_week_change_billions),
            float(stats.thirteen_week_change_billions),
        )
        updated = replace_system_factor(baseline, score)
    except Exception as exc:
        updated = replace_system_factor(
            baseline, None,
            error=f"{type(exc).__name__}: {exc}",
        )
    return baseline, updated


def _cashflow_for_anchor(anchor: date | None, *, as_of_date: date | None = None):
    """Cached, exact-date WTREGEN values only; no network calls in the API."""
    from datetime import date, timedelta
    from backend.scoring.tga_weekly_storage_v2 import fetch_weekly_tga_values

    from backend.metrics.system_liquidity import build_system_liquidity_history

    if anchor is None:
        return {"available": False, "cash_flow_flag": None,
                "interpretation": "Unavailable: system liquidity date missing."}
    evaluation_date = as_of_date or date.today()
    lag_days = (evaluation_date - anchor).days
    if lag_days < 0 or lag_days > 14:
        return {"available": False, "cash_flow_flag": None,
                "interpretation": ("Unavailable: weekly-average TGA anchor "
                                   f"{anchor} is {lag_days} days old/future; "
                                   "14-day diagnostic freshness limit.")}

    history = build_system_liquidity_history(
        lookback=14, as_of_date=as_of_date, proxy_variant="buffer"
    )
    reserves = {p.observation_date: float(p.reserve_balances_billions) for p in history}
    a4, a13 = anchor - timedelta(weeks=4), anchor - timedelta(weeks=13)
    dates = (anchor, a4, a13)
    tga = fetch_weekly_tga_values(dates)
    if any(day not in reserves or day.isoformat() not in tga for day in dates):
        missing = [str(day) for day in dates
                   if day not in reserves or day.isoformat() not in tga]
        return {"available": False, "cash_flow_flag": None,
                "interpretation": f"Unavailable: missing aligned weekly observations {missing}."}
    if as_of_date is not None and anchor > as_of_date:
        raise RuntimeError("Cash flow anchor is later than evaluation date")

    t4 = float(tga[anchor.isoformat()]) - float(tga[a4.isoformat()])
    r4 = reserves[anchor] - reserves[a4]
    t13 = float(tga[anchor.isoformat()]) - float(tga[a13.isoformat()])
    r13 = reserves[anchor] - reserves[a13]
    assessment = assess_treasury_cash_flow_v2(
        tga_change_4w_billions=t4,
        reserves_change_4w_billions=r4,
        tga_change_13w_billions=t13,
        reserves_change_13w_billions=r13,
    )
    return {**assessment.to_dict(),
            "source_dates": {"current": anchor.isoformat(),
                             "four_week": a4.isoformat(),
                             "thirteen_week": a13.isoformat()},
            "basis": "WTREGEN weekly-average TGA and WRESBAL weekly-average reserves",
            "publication_vintage_audited": False}


def get_v2_shadow_payload(as_of_date: date | None = None) -> dict[str, Any]:
    """JSON-serializable endpoint payload; safe with incomplete inputs."""
    from datetime import datetime, timezone

    v1, v2 = calculate_model_d_report(as_of_date)
    v1_a = assess_pressure_v1(v1)
    v2_dict = assess_pressure_v1(v2).to_dict()
    v2_dict["version"] = VERSION

    original = next(o for o in v2.observations if o.name == "System Liquidity")
    try:
        cash_flow = _cashflow_for_anchor(original.observation_date, as_of_date=as_of_date)
    except Exception as exc:
        cash_flow = {"available": False, "cash_flow_flag": None,
                     "interpretation": f"Unavailable: {type(exc).__name__}: {exc}"}

    # No cash-flow flag feeds back into v2 score or classification.
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "mode": "shadow",
        "model": "Reserves + ON RRP; Treasury cash flow unweighted",
        "calibration": v2_dict,
        "treasury_cash_flow": cash_flow,
        "comparison": {
            "v1_score": v1_a.score,
            "v1_classification": v1_a.classification,
            "v2_minus_v1": (
                round(v2_dict["score"] - v1_a.score, 4)
                if v1_a.score is not None and v2_dict["score"] is not None
                else None
            ),
        },
        "caveats": [
            "Shadow model; no production verdict changes.",
            "Treasury cash-flow thresholds estimated using 94 monthly samples.",
            "Historical figures are not fully publication-vintage audited.",
        ],
    }
