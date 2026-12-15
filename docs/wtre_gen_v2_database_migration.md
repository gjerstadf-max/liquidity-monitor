# WTREGEN durable storage for v2 shadow diagnostic

- New series `tga_weekly_average`: FRED `WTREGEN`, weekly, million USD from source, converted to billion USD using existing `millions_to_billions` transform.
- Existing `tga` (`WDTGAL`, Wednesday-level) remains unchanged for v1 and legacy dashboards.
- Installation changes only `backend/catalog/series.py` and `backend/scoring/model_v2.py`; new read-only ORM helper under `backend/scoring/tga_weekly_storage_v2.py`.
- `backfill_wtre_gen_v2_local.py` checks local SQLite path, backs up DB, seeds catalog, and pulls ~650 most recent weekly values through `refresh_fred_series`.
- Subsequent `refresh_market_data()` runs already refresh all active FRED catalog definitions. Inspect provider result for WTREGEN.
- The v2 cash-flow diagnostic requires matching exact TGA dates (current, -4 weeks, -13 weeks); missing dates return Unavailable, not 0. The 14-calendar-day check is an explicit *diagnostic* freshness guard and does not change the composite.
- Historical observations are **not** publication-vintage audited. Current historical observation values are not automatically the same as what was published by a replay date.
- Do not run the local backfill script against Cloud SQL. A separate migration and historic load should be planned in the correct deployed environment with backups and verified connectivity.
- The restored local ON RRP history (2020–24) must also be checked in production; it is not automatically copied from the local SQLite database.
- Avoid `git add .`; selectively stage application modules and tests after review. Do not commit `.db` backups, research caches, or temporary backup source files.
