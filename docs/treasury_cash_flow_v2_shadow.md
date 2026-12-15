# Treasury Cash-Flow Pressure — v2 shadow diagnostic

Research-only, separate from the eight-factor composite. No production verdict
is overwritten and no change is made to v1 System Liquidity.

- Weekly-average TGA: FRED `WTREGEN`, **millions** of USD, convert to billions.
- Reserve balances: FRED `WRESBAL`, **millions** of USD, convert to billions.
- Align on the same week-ending Wednesday and honor source publication times.
- `j4 = max(0, min(delta TGA 4w, -delta reserves 4w))`.
- `j13 = max(0, min(delta TGA 13w, -delta reserves 13w))`.
- **Flag** if `(j4 >= 141.5 and j13 >= 168.5)` OR
  `(j13 >= 279.2 and j4 >= 29.6)`, measured in USD billions.
- These cutoff values are historical **sample percentiles** estimated from
  94 second-Friday observations, not time-of-year adjusted and not a
  system-crisis probability. Recalibrate with daily/weekly holdout data before
  production alerting.
- Missing/stale data must display **Unavailable**, never `False`/Normal.
- A positive flag is **co-occurrence**, not a causal attribution, forecast,
  or ninth factor. It must not override the composite classification.
- Model D (`Reserves + ON RRP`) remains a distinct research scoring candidate;
  this package does **not** switch the System Liquidity score to Model D.
- The historical replay remains subject to separate publication-vintage audit.

Validated against seven reported flagged months: Jan, Feb, May 2022; Jul 2023;
Sep, Oct, Nov 2025. Do not assume this is independent external validation.
