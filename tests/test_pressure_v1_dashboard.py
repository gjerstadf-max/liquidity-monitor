"""Offline dashboard installation and API presentation-contract tests."""
import ast
from pathlib import Path

import pytest

from scripts.install_pressure_v1_dashboard import inject_template, extend_calibration


MINIMAL = '''<!doctype html><html><head><title>Dashboard</title></head><body>
<nav><button id="tab-current" aria-controls="panel-current">Current</button></nav>
<div id="panel-current" role="tabpanel" data-tab-panel="current">
<h2>Existing funding verdict</h2></div>
<div id="panel-critical-events" data-tab-panel="critical-events"></div>
</body></html>'''


def test_injects_into_current_panel_without_altering_existing_content():
    result = inject_template(MINIMAL)
    assert result.index('id="panel-current"') < result.index('PRESSURE_V1_SHADOW_PANEL_BEGIN')
    assert result.index('PRESSURE_V1_SHADOW_PANEL_BEGIN') < result.index('Existing funding verdict')
    assert result.index('PRESSURE_V1_SHADOW_PANEL_BEGIN') < result.index('panel-critical-events')
    assert 'Existing funding verdict' in result
    assert '/static/js/pressure_v1.js?v=1' in result
    assert '/static/css/pressure_v1.css?v=1' in result
    assert result.count('PRESSURE_V1_SHADOW_PANEL_BEGIN') == 1
    assert inject_template(result) == result


def test_fails_without_panel_anchor():
    with pytest.raises(ValueError, match='Could not find'):
        inject_template('<html><head></head><body><main></main></body></html>')


def test_accepts_data_tab_panel_anchor():
    base = MINIMAL.replace(' id="panel-current"', '')
    assert 'PRESSURE_V1_SHADOW_PANEL_BEGIN' in inject_template(base)


def test_calibration_serializer_exposes_weights_and_contributions():
    from backend.scoring.calibration_v1 import FACTOR_WEIGHTS, assess_pressure_v1
    from types import SimpleNamespace
    from datetime import date
    values = {key: 10.0 for key in FACTOR_WEIGHTS}
    observations = [SimpleNamespace(
        name=name, score=score, observation_date=date(2026,12,10), source_dates={}
    ) for name, score in values.items()]
    report = SimpleNamespace(
        observations=observations,
        composite=SimpleNamespace(value=10.0, coverage=1.0),
    )
    payload = assess_pressure_v1(report).to_dict()
    assert payload['factor_weights'] == dict(FACTOR_WEIGHTS)
    assert payload['factor_contributions']['Funding Conditions'] == pytest.approx(2.0)
    assert sum(payload['factor_contributions'].values()) == pytest.approx(10.0)


def test_calibration_patch_is_valid_python_and_idempotent():
    source = Path('backend/scoring/calibration_v1.py').read_text(encoding='utf-8')
    result = extend_calibration(source)
    ast.parse(result)
    assert result == source
