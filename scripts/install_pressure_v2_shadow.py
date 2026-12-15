#!/usr/bin/env python3
"""Carefully install an explicit 'buffer' variant and independent v2 shadow API/UI.

No DB writes. Original system liquidity method defaults to 'legacy' so v1 is
unchanged. This installer validates all edits *before* creating any backups or
writing files. Refuses unexpected source layouts.
"""
from __future__ import annotations

import ast
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path.cwd()
METRICS = ROOT / "backend/metrics/system_liquidity.py"
ROUTES = ROOT / "backend/api/routes.py"
TEMPLATE = ROOT / "templates/index.html"
CSS = ROOT / "static/css/pressure_v2.css"
JS = ROOT / "static/js/pressure_v2.js"

ROUTE = '''

# =============================================================
# LIQUIDITY PRESSURE SCORE v2 — INDEPENDENT SHADOW API
# =============================================================
@router.get("/pressure/v2")
def get_liquidity_pressure_v2():
    """Research candidate: reserves + ON RRP, unweighted TGA diagnostic."""
    from backend.scoring.model_v2 import get_v2_shadow_payload
    return get_v2_shadow_payload()
'''

PANEL = '''
<!-- PRESSURE_V2_SHADOW_PANEL_BEGIN -->
<section id="pressure-v2-shadow" class="pressure-v2" aria-labelledby="pressure-v2-title">
  <div class="pressure-v2-head">
    <div>
      <p class="pressure-v2-kicker">Research candidate · v2 shadow</p>
      <h2 id="pressure-v2-title">Liquidity Buffer — Model D</h2>
      <p>Reserves + ON RRP. The existing eight-factor weights and production verdict remain unchanged.</p>
    </div>
    <span id="pressure-v2-badge" class="pressure-v2-badge">Loading</span>
  </div>
  <div class="pressure-v2-metrics">
    <div><div class="pressure-v2-label">v2 pressure score</div><div class="pressure-v2-big"><span id="pressure-v2-score">—</span><small> / 100</small></div></div>
    <div><div class="pressure-v2-label">vs. v1 score</div><div class="pressure-v2-value" id="pressure-v2-delta">—</div></div>
    <div><div class="pressure-v2-label">Data coverage</div><div class="pressure-v2-value" id="pressure-v2-coverage">—</div></div>
  </div>
  <p id="pressure-v2-status" class="pressure-v2-note" role="status">Loading…</p>
  <div class="pressure-v2-cash">
    <div class="pressure-v2-cash-title">Treasury Cash-Flow Pressure <span class="pressure-v2-unweighted">Separate, 0% composite weight</span></div>
    <p id="pressure-v2-cash-status">Loading…</p>
    <div class="pressure-v2-cash-values"><span>Joint 4-week: <strong id="pressure-v2-joint4">—</strong></span><span>Joint 13-week: <strong id="pressure-v2-joint13">—</strong></span></div>
    <p id="pressure-v2-cash-dates" class="pressure-v2-note"></p>
  </div>
  <div id="pressure-v2-alerts" class="pressure-v2-alerts" hidden></div>
  <details><summary>v2 factor scores and observation dates</summary>
    <div class="pressure-v2-scroll"><table><thead><tr><th>Factor</th><th>Weight</th><th>Severity</th><th>Points</th><th>Observation</th></tr></thead>
      <tbody id="pressure-v2-factors"><tr><td colspan="5">Loading…</td></tr></tbody></table></div>
  </details>
  <p class="pressure-v2-footnote">Experimental shadow model. Provisional thresholds from 94 monthly samples; the historical series are not fully vintage-audited.</p>
</section>
<!-- PRESSURE_V2_SHADOW_PANEL_END -->
'''


def _one_replace(text: str, old: str, new: str, label: str) -> str:
    count = text.count(old)
    if count != 1:
        raise ValueError(f"{label}: expected exactly one anchor, found {count}")
    return text.replace(old, new, 1)


def patch_metrics(src: str) -> str:
    """Minimal explicit variant in existing two functions, reusing math as-is."""
    tree = ast.parse(src)
    names = {n.name: n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    required = ("build_system_liquidity_history", "system_liquidity_history_metrics")
    if any(name not in names for name in required):
        raise ValueError("Required system liquidity functions not found")

    # Refuse partially installed/modified source. A complete prior install is
    # handled in main() only when both API and template markers exist too.
    if 'proxy_variant: str = "legacy"' in src:
        raise ValueError("Liquidity variant appears partly installed")

    lines = src.splitlines(keepends=True)
    for name in sorted(required, key=lambda k: names[k].lineno, reverse=True):
        func = names[name]
        start, end = func.lineno - 1, func.end_lineno
        segment = "".join(lines[start:end])
        signature_anchor = "    as_of_date: date | None = None,\n"
        segment = _one_replace(
            segment, signature_anchor,
            signature_anchor + '    *,\n    proxy_variant: str = "legacy",\n',
            f"{name} signature",
        )
        if name == "build_system_liquidity_history":
            segment = _one_replace(
                segment, "    if lookback < 1:\n",
                '    if proxy_variant not in ("legacy", "buffer"):\n'
                '        raise ValueError("Unknown system liquidity proxy variant")\n\n'
                '    if lookback < 1:\n',
                "build variant validation",
            )
            pattern = re.compile(
                r"(?m)^        net_liquidity = \(\n(?P<terms>(?:[^\n]*\n){1,9}?)        \)\n"
            )
            matches = list(pattern.finditer(segment))
            if len(matches) != 1:
                raise ValueError(f"Unexpected net_liquidity expression: {len(matches)} matches")
            expr = matches[0].group("terms")
            if not all(token in expr for token in ("reserve_value", "rrp_value", "tga_value")):
                raise ValueError("Existing net liquidity formula differs from expected")
            replacement = (
                '        net_liquidity = (\n'
                '            reserve_value + rrp_value\n'
                '            if proxy_variant == "buffer"\n'
                '            else reserve_value + rrp_value - tga_value\n'
                '        )\n'
            )
            segment = segment[:matches[0].start()] + replacement + segment[matches[0].end():]
        else:
            segment = _one_replace(
                segment,
                '        as_of_date=as_of_date\n    )',
                '        as_of_date=as_of_date,\n        proxy_variant=proxy_variant,\n    )',
                'historical metrics delegation',
            )
        lines[start:end] = [segment]
    result = "".join(lines)
    ast.parse(result, filename=str(METRICS))
    return result


def patch_routes(src: str) -> str:
    if '@router.get("/pressure/v1")' not in src:
        raise ValueError("Cannot find v1 route; refusing unrelated installation")
    if '@router.get("/pressure/v2")' in src:
        raise ValueError("v2 route exists without full installation")
    result = src.rstrip() + "\n" + ROUTE
    ast.parse(result, filename=str(ROUTES))
    return result


def patch_template(src: str) -> str:
    marker = "<!-- PRESSURE_V1_SHADOW_PANEL_END -->"
    if src.count(marker) != 1:
        raise ValueError("Expected one existing v1 panel end marker")
    if "PRESSURE_V2_SHADOW_PANEL_BEGIN" in src:
        raise ValueError("v2 panel already exists without full installation")
    result = src.replace(marker, marker + "\n" + PANEL, 1)
    if result.count("</head>") != 1 or result.count("</body>") != 1:
        raise ValueError("Unexpected Jinja document delimiters")
    result = result.replace(
        "</head>",
        '  <link rel="stylesheet" href="/static/css/pressure_v2.css?v=1">\n</head>', 1
    ).replace(
        "</body>",
        '  <script src="/static/js/pressure_v2.js?v=1" defer></script>\n</body>', 1
    )
    return result


def main() -> None:
    if not METRICS.exists() or not ROUTES.exists() or not TEMPLATE.exists():
        raise SystemExit("Run from the liquidity-monitor release worktree")
    for required in (
        ROOT / "backend/scoring/model_v2.py",
        ROOT / "backend/scoring/treasury_cash_flow_v2.py",
        ROOT / "scripts/assets/pressure_v2.css",
        ROOT / "scripts/assets/pressure_v2.js",
    ):
        if not required.is_file():
            raise SystemExit(f"Required v2 file missing: {required}")
    src = {p: p.read_text(encoding="utf-8") for p in (METRICS, ROUTES, TEMPLATE)}
    fully_installed = (
        'proxy_variant: str = "legacy"' in src[METRICS]
        and '@router.get("/pressure/v2")' in src[ROUTES]
        and 'PRESSURE_V2_SHADOW_PANEL_BEGIN' in src[TEMPLATE]
        and CSS.is_file() and JS.is_file()
    )
    if fully_installed:
        print("v2 shadow API and dashboard already installed; no modifications made.")
        return
    if CSS.exists() or JS.exists():
        raise SystemExit("v2 static target already exists; refusing overwrite")

    # Fail-closed: validate every proposed edit before writing a single file.
    changes = {
        METRICS: patch_metrics(src[METRICS]),
        ROUTES: patch_routes(src[ROUTES]),
        TEMPLATE: patch_template(src[TEMPLATE]),
    }
    css = (ROOT / "scripts/assets/pressure_v2.css").read_text(encoding="utf-8")
    js = (ROOT / "scripts/assets/pressure_v2.js").read_text(encoding="utf-8")
    if not css.strip() or not js.strip():
        raise SystemExit("Empty v2 assets")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    for target in changes:
        backup = target.with_name(target.name + f".pre-v2-{stamp}")
        shutil.copy2(target, backup)
        print("Backup:", backup)
    for target, proposed in changes.items():
        target.write_text(proposed, encoding="utf-8")
        print("Updated:", target)
    CSS.parent.mkdir(parents=True, exist_ok=True)
    JS.parent.mkdir(parents=True, exist_ok=True)
    CSS.write_text(css, encoding="utf-8")
    JS.write_text(js, encoding="utf-8")
    print("Added GET /api/pressure/v2 and a side-by-side v2 shadow dashboard panel.")
    print("The /api/snapshot endpoint and existing v1 computation remain unchanged.")
    print("Next: refresh local WTREGEN research cache and run tests.")


if __name__ == "__main__":
    main()
