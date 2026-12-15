"""WTREGEN catalog and database-v2 regression checks. No network or DB writes."""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest

from scripts.install_wtre_gen_db_v2 import patch_catalog, patch_model


def test_catalog_adds_unique_wtre_gen_entry():
    from pathlib import Path
    src = Path("backend/catalog/series.py").read_text()
    assert src.count('symbol="tga_weekly_average"') == 1
    from backend.catalog.series import SYSTEM_LIQUIDITY_SERIES
    definition = next(d for d in SYSTEM_LIQUIDITY_SERIES
                      if d.symbol == "tga_weekly_average")
    assert definition.external_id == "WTREGEN"
    assert definition.transform == "millions_to_billions"
    assert definition.provider == "fred"
    assert any(d.symbol == "tga" and d.external_id == "WDTGAL"
               for d in SYSTEM_LIQUIDITY_SERIES)


def test_model_uses_db_not_json_cache():
    from pathlib import Path
    code = Path("backend/scoring/model_v2.py").read_text()
    assert "fetch_weekly_tga_values" in code
    assert "wtre_gen_weekly_average.json" not in code


def test_installers_idempotent():
    from pathlib import Path
    catalog = Path("backend/catalog/series.py").read_text()
    model = Path("backend/scoring/model_v2.py").read_text()
    assert patch_catalog(catalog) == catalog
    assert patch_model(model) == model


def test_no_anchor_is_unavailable():
    from backend.scoring.model_v2 import _cashflow_for_anchor
    outcome = _cashflow_for_anchor(None)
    assert outcome["available"] is False
    assert outcome["cash_flow_flag"] is None


def test_stale_anchor_is_unavailable_without_db(monkeypatch):
    from backend.scoring.model_v2 import _cashflow_for_anchor
    outcome = _cashflow_for_anchor(date(2026, 11, 11), as_of_date=date(2026, 12, 14))
    assert outcome["available"] is False
    assert outcome["cash_flow_flag"] is None
    assert "freshness" in outcome["interpretation"]


def test_missing_weekly_tga_never_becomes_zero(monkeypatch):
    from backend.scoring.model_v2 import _cashflow_for_anchor
    from backend.metrics import system_liquidity as sl
    from backend.scoring import tga_weekly_storage_v2 as storage

    current = date(2026, 12, 9)
    d4 = date(2026, 11, 11)
    d13 = date(2026, 9, 9)
    points = [SimpleNamespace(observation_date=d,
                              reserve_balances_billions=Decimal(v))
              for d, v in ((current, "2992.295"), (d4, "2960.603"),
                           (d13, "2991.310"))]
    monkeypatch.setattr(sl, "build_system_liquidity_history", lambda **kw: points)
    monkeypatch.setattr(storage, "fetch_weekly_tga_values", lambda ds: {
        current.isoformat(): 867.519, d4.isoformat(): 914.370,
    })
    outcome = _cashflow_for_anchor(current, as_of_date=date(2026, 12, 11))
    assert outcome["available"] is False
    assert outcome["cash_flow_flag"] is None
    assert d13.isoformat() in outcome["interpretation"]


def test_exact_weekly_tga_computes_cashflow(monkeypatch):
    from backend.scoring.model_v2 import _cashflow_for_anchor
    from backend.metrics import system_liquidity as sl
    from backend.scoring import tga_weekly_storage_v2 as storage

    current = date(2026, 12, 9)
    d4 = date(2026, 11, 11)
    d13 = date(2026, 9, 9)
    points = [SimpleNamespace(observation_date=d,
                              reserve_balances_billions=Decimal(v))
              for d, v in ((current, "2992.295"), (d4, "2960.603"),
                           (d13, "2991.310"))]
    monkeypatch.setattr(sl, "build_system_liquidity_history", lambda **kw: points)
    monkeypatch.setattr(storage, "fetch_weekly_tga_values", lambda ds: {
        current.isoformat(): 867.519,
        d4.isoformat(): 914.370,
        d13.isoformat(): 883.335,
    })
    outcome = _cashflow_for_anchor(current, as_of_date=date(2026, 12, 11))
    assert outcome["available"] is True
    assert outcome["cash_flow_flag"] is False
    assert outcome["tga_change_4w_billions"] == pytest.approx(-46.851)
    assert outcome["reserves_change_4w_billions"] == pytest.approx(31.692)
    assert outcome["joint_4w_billions"] == 0


def test_exact_tga_db_query(monkeypatch):
    from backend.metrics import system_liquidity as sl
    from backend.scoring.tga_weekly_storage_v2 import fetch_weekly_tga_values

    day = date(2026, 12, 9)

    class FakeSession:
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def scalar(self, query): return SimpleNamespace(id=22)
        def scalars(self, query):
            return SimpleNamespace(all=lambda: [
                SimpleNamespace(observation_date=day, value=Decimal("867.519"))
            ])

    monkeypatch.setattr(sl, "get_session", lambda: FakeSession())
    assert fetch_weekly_tga_values([day]) == {day.isoformat(): 867.519}
