#!/usr/bin/env python3
"""Add a shadow-only pressure panel to the existing Jinja dashboard.

Run from the scoring worktree. Backups precede changes; no DB, API, or
Cloud Run changes are made. Fail closed if expected anchors are absent.
"""
from __future__ import annotations

import ast
from datetime import datetime, timezone
from pathlib import Path
import re
import shutil

ROOT = Path.cwd()
TEMPLATE = ROOT / "templates/index.html"
SCORING = ROOT / "backend/scoring/calibration_v1.py"
CSS_DEST = ROOT / "static/css/pressure_v1.css"
JS_DEST = ROOT / "static/js/pressure_v1.js"
ASSETS = Path(__file__).resolve().parent / "assets"
MARKER = '<!-- PRESSURE_V1_SHADOW_PANEL_BEGIN -->'
STYLE_TAG = '<link rel="stylesheet" href="/static/css/pressure_v1.css?v=1">'
SCRIPT_TAG = '<script src="/static/js/pressure_v1.js?v=1" defer></script>'

# A Jinja page may use section, div or article for the Current Conditions tab.
TAG = re.compile(r"<(?P<tag>[a-zA-Z][\w:-]*)\b(?P<attrs>[^<>]*)>", re.DOTALL)
PANEL_ID = re.compile(r"\bid\s*=\s*(['\"])panel-current\1")
PANEL_DATA = re.compile(r"\bdata-tab-panel\s*=\s*(['\"])current\1")

PANEL = '''
        <!-- PRESSURE_V1_SHADOW_PANEL_BEGIN -->
        <section id="pressure-v1-shadow" class="pressure-v1" aria-labelledby="pressure-v1-title">
          <div class="pressure-v1-top">
            <div>
              <p class="pressure-v1-kicker">Research indicator · Shadow mode</p>
              <h2 id="pressure-v1-title">Liquidity Pressure Score</h2>
              <p class="pressure-v1-note">A separate numerical assessment. Existing production verdicts are unchanged.</p>
            </div>
            <span id="pressure-v1-classification" class="pressure-v1-badge" aria-live="polite">Loading</span>
          </div>
          <div class="pressure-v1-main">
            <div class="pressure-v1-number"><span id="pressure-v1-score">—</span><span class="pressure-v1-denom"> / 100</span></div>
            <div class="pressure-v1-chart">
              <div class="pressure-v1-scale" aria-hidden="true"><span class="pressure-v1-scale-normal"></span><span class="pressure-v1-scale-watch"></span><span class="pressure-v1-scale-stressed"></span><span id="pressure-v1-marker" class="pressure-v1-marker" hidden></span></div>
              <div class="pressure-v1-ticks"><span>Normal &lt;15</span><span>Watch 15–25</span><span>Stressed ≥25</span></div>
            </div>
          </div>
          <p id="pressure-v1-status" class="pressure-v1-status" role="status">Loading the numerical assessment…</p>
          <div id="pressure-v1-alerts" class="pressure-v1-alerts" aria-live="polite" hidden></div>
          <details class="pressure-v1-details">
            <summary>Eight-factor breakdown and observation dates</summary>
            <div class="pressure-v1-table-scroll">
              <table class="pressure-v1-table">
                <thead><tr><th scope="col">Factor</th><th scope="col">Weight</th><th scope="col">Severity</th><th scope="col">Weighted points</th><th scope="col">Source observations</th></tr></thead>
                <tbody id="pressure-v1-factor-rows"><tr><td colspan="5">Loading factor data…</td></tr></tbody>
              </table>
            </div>
          </details>
          <p class="pressure-v1-disclaimer">Experimental calibration; thresholds reflect historical score percentiles, not crisis probabilities. Not the existing Funding Signal.</p>
        </section>
        <!-- PRESSURE_V1_SHADOW_PANEL_END -->
'''


def inject_template(original: str) -> str:
    """Return modified Jinja text; leave all existing content untouched."""
    if MARKER in original:
        return original
    if '</head>' not in original or '</body>' not in original:
        raise ValueError("Expected closing head and body tags are missing")

    panel_end = None
    for match in TAG.finditer(original):
        attrs = match.group('attrs')
        if PANEL_ID.search(attrs) or PANEL_DATA.search(attrs):
            if match.group('tag').lower() not in ('section', 'div', 'article'):
                raise ValueError(f"Unexpected current panel element: {match.group('tag')}")
            panel_end = match.end()
            break
    if panel_end is None:
        raise ValueError("Could not find id='panel-current' or data-tab-panel='current'. No changes made.")

    proposed = original[:panel_end] + '\n' + PANEL + original[panel_end:]
    proposed = proposed.replace('</head>', f'    {STYLE_TAG}\n</head>', 1)
    proposed = proposed.replace('</body>', f'    {SCRIPT_TAG}\n</body>', 1)
    return proposed


def extend_calibration(original: str) -> str:
    """Serialize weights/contributions using the model's existing weight table."""
    anchor = '        return asdict(self)'
    if '"factor_contributions"' in original:
        return original
    if original.count(anchor) != 1:
        raise ValueError('Expected unique PressureV1Assessment.to_dict() serialization anchor')
    replacement = '''        result = asdict(self)
        # API presentation metadata derived from the same weights used by
        # the original eight-factor composite, not a duplicate UI formula.
        result["factor_weights"] = dict(FACTOR_WEIGHTS)
        result["factor_contributions"] = {
            name: (None if self.factor_scores.get(name) is None
                   else self.factor_scores[name] * weight)
            for name, weight in FACTOR_WEIGHTS.items()
        }
        return result'''
    proposed = original.replace(anchor, replacement, 1)
    ast.parse(proposed, filename=str(SCORING))
    return proposed


def main() -> None:
    required = [TEMPLATE, SCORING, ASSETS / 'pressure_v1.css', ASSETS / 'pressure_v1.js']
    for path in required:
        if not path.is_file():
            raise SystemExit(f'Missing required source: {path}')

    template_original = TEMPLATE.read_text(encoding='utf-8')
    scoring_original = SCORING.read_text(encoding='utf-8')
    already_template = MARKER in template_original
    already_scoring = '"factor_contributions"' in scoring_original
    if already_template and already_scoring and CSS_DEST.is_file() and JS_DEST.is_file():
        print('Pressure v1 dashboard already installed. No files changed.')
        return
    if already_template and (not CSS_DEST.is_file() or not JS_DEST.is_file()):
        raise SystemExit('Panel already present but static assets missing; refusing partial overwrite.')

    proposed_template = inject_template(template_original)
    proposed_scoring = extend_calibration(scoring_original)

    for asset in (CSS_DEST, JS_DEST):
        if asset.exists():
            raise SystemExit(f'Refusing to overwrite existing static asset: {asset}')

    # Validate all source/material before modifying any files.
    css_source = (ASSETS / 'pressure_v1.css').read_text(encoding='utf-8')
    js_source = (ASSETS / 'pressure_v1.js').read_text(encoding='utf-8')
    if not css_source.strip() or not js_source.strip():
        raise SystemExit('Missing or empty dashboard assets.')

    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    for target in (TEMPLATE, SCORING):
        if (target == TEMPLATE and proposed_template == template_original) or (
            target == SCORING and proposed_scoring == scoring_original
        ):
            continue
        backup = target.with_name(target.name + f'.backup-pressure-ui-{stamp}')
        shutil.copy2(target, backup)
        print('Backup:', backup)

    CSS_DEST.parent.mkdir(parents=True, exist_ok=True)
    JS_DEST.parent.mkdir(parents=True, exist_ok=True)
    CSS_DEST.write_text(css_source, encoding='utf-8')
    JS_DEST.write_text(js_source, encoding='utf-8')
    TEMPLATE.write_text(proposed_template, encoding='utf-8')
    SCORING.write_text(proposed_scoring, encoding='utf-8')
    print('Added panel to Current Conditions tab:', TEMPLATE)
    print('Added static dashboard styles:', CSS_DEST)
    print('Added asynchronous dashboard logic:', JS_DEST)
    print('Added contribution/weight metadata to shadow calibration serializer:', SCORING)
    print('Existing /api/snapshot and existing verdict are untouched.')

if __name__ == '__main__':
    main()
