# Liquidity Pressure Score v2 — shadow specification

**Not a replacement for the production verdict or v1 shadow model.**

- Eight-factor weighted score remains unchanged except for the definition of the **System Liquidity** factor (15% weight).
- v1 proxy: weekly-average bank reserves + Wednesday ON RRP − Wednesday TGA.
- v2 Model D: weekly-average bank reserves + Wednesday ON RRP; uses the same 52-week percentile, four-week and thirteen-week change calculations, and the same 0–100 severity scoring function.
- No temporary function patching: `system_liquidity_history_metrics(..., proxy_variant="buffer")` is an explicit optional argument. The default `"legacy"` preserves the previous calculation.
- Current classification cutoffs remain **Normal <15**, **Watch 15 to <25**, **Stressed ≥25**, provisionally calibrated from approximately 94 second-Friday historical observations.
- Treasury Cash-Flow Pressure is a separate unweighted diagnostic using **WTREGEN** weekly-average TGA and **WRESBAL** weekly-average reserves. Four-week and thirteen-week joint pressure = max(0, min(change in TGA, minus change in reserves)).
- Cash-flow flag: (joint 4w ≥141.5B and joint 13w ≥168.5B) OR (joint 13w ≥279.2B and joint 4w ≥29.6B).
- Cash-flow flag does **not** modify the composite category and does not imply causality.
- FRED `WTREGEN` source is fetched manually into a local cache by `scripts/update_tga_weekly_average_v2.py`; the endpoint never fetches from FRED and never writes observations. Missing cache or missing aligned dates -> unavailable cash-flow diagnostic, not a zero pressure reading.
- This is a source-observation study, **not** a fully release-vintage audited historical backtest. The cache contains latest revised FRED historical values, so period-as-of evaluation must not be described as information actually published at that time.
- Reserve + ON RRP is an analytical stock proxy; reserve balances and ON RRP liabilities are not perfectly interchangeable.
- This package should be kept in shadow testing until the FRED cache refresh is integrated into the existing daily refresh, publication-time rules are audited, and the full suite is run.
