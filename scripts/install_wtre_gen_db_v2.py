#!/usr/bin/env python3
"""Install catalog WTREGEN series + database-backed v2 diagnostic, safely.

Run from project root after unpacking package. No DB writes or network calls.
This script refuses unexpected source layouts and preserves source backups.
"""
from __future__ import annotations

import ast
from datetime import datetime, timezone
from pathlib import Path
import shutil

ROOT = Path.cwd()
CATALOG = ROOT / "backend/catalog/series.py"
MODEL = ROOT / "backend/scoring/model_v2.py"
STORAGE = ROOT / "backend/scoring/tga_weekly_storage_v2.py"

NEW_DEFINITION = '''    SeriesDefinition(
        symbol="tga_weekly_average",
        name="U.S. Treasury General Account — Weekly Average",
        category="Funding",
        frequency="Weekly",
        units="USD Billions",
        provider="fred",
        external_id="WTREGEN",
        source_units="USD Millions",
        transform="millions_to_billions",
        role="core",
    ),

'''


def patch_catalog(src: str) -> str:
    if 'symbol="tga_weekly_average"' in src:
        if 'external_id="WTREGEN"' not in src:
            raise ValueError("tga_weekly_average exists with unexpected FRED mapping")
        return src
    anchor = '    SeriesDefinition(\n        symbol="on_rrp",'
    if src.count(anchor) != 1:
        raise ValueError("Could not uniquely locate ON RRP after TGA catalog entry")
    if 'external_id="WDTGAL"' not in src or 'symbol="tga"' not in src:
        raise ValueError("Expected legacy TGA catalog entry is missing")
    result = src.replace(anchor, NEW_DEFINITION + anchor, 1)
    ast.parse(result)
    return result


def patch_model(src: str) -> str:
    if "fetch_weekly_tga_values" in src:
        if 'wtre_gen_weekly_average.json' in src:
            raise ValueError("Partially migrated model has both JSON and DB readers")
        return src
    tree = ast.parse(src)
    function = next((node for node in tree.body if isinstance(node, ast.FunctionDef)
                     and node.name == "_cashflow_for_anchor"), None)
    if function is None:
        raise ValueError("Could not locate _cashflow_for_anchor")
    lines = src.splitlines(keepends=True)
    start, end = function.lineno - 1, function.end_lineno
    block = ''.join(lines[start:end])

    def one(old, new, description):
        nonlocal block
        if block.count(old) != 1:
            raise ValueError(f"Unexpected v2 {description} implementation")
        block = block.replace(old, new, 1)

    one('    from datetime import timedelta\n',
        '    from datetime import date, timedelta\n', 'datetime import')
    one('    from pathlib import Path\n    import json\n',
        '    from backend.scoring.tga_weekly_storage_v2 import fetch_weekly_tga_values\n',
        'cache imports')

    cache_start = block.find('    cache = Path(__file__)')
    cache_end = block.find('    history = build_system_liquidity_history(', cache_start)
    if cache_start < 0 or cache_end < 0:
        raise ValueError("Could not locate original JSON cache loader")
    if block[cache_start:cache_end].count('wtre_gen_weekly_average.json') != 1:
        raise ValueError("Unrecognized JSON cache format")
    block = block[:cache_start] + block[cache_end:]
    one('    dates = (anchor, a4, a13)\n',
        '    dates = (anchor, a4, a13)\n'
        '    tga = fetch_weekly_tga_values(dates)\n',
        'weekly observation alignment')

    # Add freshness to the cash-flow diagnostic in addition to date alignment.
    # Explicit replay dates validate relative to their requested date.
    original = ('    if anchor is None:\n'
                '        return {"available": False, "cash_flow_flag": None,\n'
                '                "interpretation": "Unavailable: system liquidity date missing."}\n')
    replacement = original + (
        '    evaluation_date = as_of_date or date.today()\n'
        '    lag_days = (evaluation_date - anchor).days\n'
        '    if lag_days < 0 or lag_days > 14:\n'
        '        return {"available": False, "cash_flow_flag": None,\n'
        '                "interpretation": ("Unavailable: weekly-average TGA anchor "\n'
        '                                   f"{anchor} is {lag_days} days old/future; "\n'
        '                                   "14-day diagnostic freshness limit.")}\n')
    one(original, replacement, 'missing-anchor handling')
    lines[start:end] = [block]
    result = ''.join(lines)
    ast.parse(result)
    if 'wtre_gen_weekly_average.json' in result:
        raise ValueError("JSON cache reference remains after migration")
    return result


def main():
    if not all(path.is_file() for path in (CATALOG, MODEL, STORAGE)):
        raise SystemExit("Run from the scoring worktree after extracting all package files")
    old_catalog = CATALOG.read_text(encoding="utf-8")
    old_model = MODEL.read_text(encoding="utf-8")
    changes = {
        CATALOG: patch_catalog(old_catalog),
        MODEL: patch_model(old_model),
    }
    changes = {p: content for p, content in changes.items()
               if content != p.read_text(encoding="utf-8")}
    if not changes:
        print("WTREGEN DB integration already installed; no source changes.")
        return
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    for path, content in changes.items():
        backup = path.with_name(f"{path.name}.pre-wtregen-{stamp}")
        shutil.copy2(path, backup)
        path.write_text(content, encoding="utf-8")
        print("Backed up:", backup)
        print("Updated:", path)
    print("Catalog entry added; v2 cash-flow now reads exact WTREGEN dates from DB.")
    print("No database records changed. v1 and /api/snapshot unchanged.")


if __name__ == "__main__":
    main()
