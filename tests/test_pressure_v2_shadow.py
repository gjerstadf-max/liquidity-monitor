"""v2 shadow tests; no database writes or network calls."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from backend.scoring.calibration_v1 import FACTOR_WEIGHTS, assess_pressure_v1
from backend.scoring.model_v2 import replace_system_factor
from scripts.install_pressure_v2_shadow import patch_metrics, patch_routes, patch_template


@dataclass(frozen=True)
class Observation:
    name: str
    score: float | None
    observation_date: date | None
    source_dates: dict
    error: str | None = None


@dataclass(frozen=True)
class Report:
    as_of_date: date | None
    composite: object
    observations: tuple


def sample_report():
    obs = tuple(Observation(n, 10.0, date(2026, 12, 9),
                            {"system_liquidity": date(2026, 12, 9)})
                for n in FACTOR_WEIGHTS)
    from backend.scoring.composite import calculate_liquidity_pressure_score
    scores = {o.name: o.score for o in obs}
    return Report(None, calculate_liquidity_pressure_score(scores), obs)


def test_model_d_replaces_only_system_factor_without_mutating_baseline():
    old = sample_report()
    new = replace_system_factor(old, 50.0)
    assert next(o for o in old.observations if o.name == "System Liquidity").score == 10.0
    assert next(o for o in new.observations if o.name == "System Liquidity").score == 50.0
    assert new.composite.value == pytest.approx(old.composite.value + 6.0)
    assert len(new.observations) == 8
    assert new.composite.coverage == pytest.approx(1.0)


def test_unavailable_system_score_means_unavailable_composite():
    new = replace_system_factor(sample_report(), None, error="stale observation")
    assessed = assess_pressure_v1(new)
    assert assessed.classification == "Unavailable"
    assert assessed.score is None
    assert assessed.coverage == pytest.approx(.85)
    assert assessed.missing_factors == ("System Liquidity",)


def test_invalid_factor_registry_fails_closed():
    old = sample_report()
    fake = Report(None, old.composite, old.observations[:-1])
    with pytest.raises(ValueError, match="Unexpected factor"):
        replace_system_factor(fake, 40.0)


def test_cashflow_separate_and_unweighted():
    from backend.scoring import model_v2 as v2
    old = sample_report()
    with patch.object(v2, "calculate_model_d_report", return_value=(old, replace_system_factor(old, 50.0))), \
         patch.object(v2, "_cashflow_for_anchor", return_value={"available": True, "cash_flow_flag": True}):
        result = v2.get_v2_shadow_payload()
    assert result["mode"] == "shadow"
    assert result["calibration"]["version"].startswith("liquidity-pressure-v2")
    assert result["treasury_cash_flow"]["cash_flow_flag"] is True
    assert result["comparison"]["v2_minus_v1"] == pytest.approx(6.0)


def test_no_tga_cache_yields_unavailable_diagnostic(monkeypatch):
    from backend.scoring import model_v2 as v2
    # Always valid to call with None source date; never fabricate zero.
    payload = v2._cashflow_for_anchor(None)
    assert payload["available"] is False
    assert payload["cash_flow_flag"] is None


EXAMPLE_METRICS = '''\
from datetime import date
from decimal import Decimal
from dataclasses import dataclass
@dataclass
class SystemLiquidityPoint:
    net_liquidity_proxy_billions: Decimal

def build_system_liquidity_history(
    lookback: int = 52,
    as_of_date: date | None = None,
) -> list[SystemLiquidityPoint]:
    if lookback < 1:
        raise ValueError("bad")
    for reserve_value, rrp_value, tga_value in [(Decimal(100), Decimal(30), Decimal(40))]:
        net_liquidity = (
            reserve_value
            + rrp_value
            - tga_value
        )
    return [SystemLiquidityPoint(net_liquidity)]

def system_liquidity_history_metrics(
    lookback: int = 52,
    as_of_date: date | None = None,
):
    history = build_system_liquidity_history(
        lookback=lookback,
        as_of_date=as_of_date
    )
    return history[0].net_liquidity_proxy_billions
'''


def test_installer_explicit_variant_preserves_legacy():
    code = patch_metrics(EXAMPLE_METRICS)
    namespace = {}
    exec(compile(code, "test_metrics", "exec"), namespace)
    fn = namespace["system_liquidity_history_metrics"]
    assert fn() == 90
    assert fn(proxy_variant="legacy") == 90
    assert fn(proxy_variant="buffer") == 130
    with pytest.raises(ValueError, match="Unknown"):
        fn(proxy_variant="bad")


def test_installer_rejects_unsupported_metrics_layout():
    with pytest.raises(ValueError):
        patch_metrics("def system_liquidity_history_metrics(): pass")


def test_route_and_template_patches_preserve_legacy_markers():
    routes = 'router = 1\n@router.get("/pressure/v1")\ndef v1():\n    return 1\n'
    modified = patch_routes(routes)
    assert '@router.get("/pressure/v1")' in modified
    assert '@router.get("/pressure/v2")' in modified
    html = '<head></head><body><!-- PRESSURE_V1_SHADOW_PANEL_END --></body>'
    updated = patch_template(html)
    assert 'PRESSURE_V1_SHADOW_PANEL_END' in updated
    assert 'PRESSURE_V2_SHADOW_PANEL_BEGIN' in updated
    assert '/static/js/pressure_v2.js' in updated
