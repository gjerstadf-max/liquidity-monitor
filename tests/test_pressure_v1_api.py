"""Lightweight route wiring tests. No live DB or web requests."""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import Mock


def test_v1_route_is_registered():
    from backend.api.routes import router
    paths = [r.path for r in router.routes]
    assert "/api/snapshot" in paths
    assert "/api/pressure/v1" in paths


def test_v1_endpoint_returns_shadow_assessment(monkeypatch):
    from backend.api.routes import get_liquidity_pressure_v1
    import backend.scoring.calibration_v1 as calibration
    import backend.scoring.service as service

    fake_report = object()
    scorer = Mock(return_value=fake_report)
    annotation = Mock(return_value=SimpleNamespace(to_dict=lambda: {
        "version": "liquidity-pressure-v1.0-shadow",
        "classification": "Unavailable",
        "score": None,
        "complete": False,
        "coverage": 0.92,
        "alerts": [],
    }))
    monkeypatch.setattr(service, "calculate_pressure_score", scorer)
    monkeypatch.setattr(calibration, "assess_pressure_v1", annotation)

    payload = get_liquidity_pressure_v1()
    assert payload["mode"] == "shadow"
    assert payload["generated_at"].endswith("+00:00")
    assert payload["calibration"]["classification"] == "Unavailable"
    assert payload["calibration"]["score"] is None
    scorer.assert_called_once_with(strict=False)
    annotation.assert_called_once_with(fake_report)
