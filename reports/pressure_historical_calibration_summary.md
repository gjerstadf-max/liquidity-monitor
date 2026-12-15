# Liquidity Pressure Score — historical monthly calibration

**Dataset:** `reports/pressure_monthly_calibration.csv`. **Coverage:** 94 of 95 scheduled months (98.9%).

**Methodology:** One evaluation per month (second Friday), unchanged eight-factor weights; the observations with missing factor scores are excluded from distribution statistics. Historical scores are *provisional* until non-ALFRED publication timing, revisions, and source availability are audited. This table should not be read as daily peak stress.

## Overall composite distribution

| Statistic | Existing proxy | Reserve-only alternative |
|---|---:|---:|
| Count | 94 | 94 |
| Minimum | 1.41 | 1.40 |
| P25 | 7.12 | 6.65 |
| Median / P50 | 10.36 | 10.06 |
| P75 | 15.04 | 15.45 |
| P90 | 20.69 | 20.61 |
| P95 | 24.64 | 25.79 |
| P99 | 30.40 | 34.03 |
| Maximum | 42.44 | 40.96 |
| Mean | 11.74 | 11.58 |

*Percentiles use linear interpolation between ordered observations. P99 is especially unstable with fewer than 100 complete months.*

## Frequency above exploratory levels

These are diagnostic cutoffs, **not proposed Normal / Watch / Stressed boundaries**.

| Composite at or above | Months | Share of complete months |
|---|---:|---:|
| 15 | 24 | 25.5% |
| 20 | 11 | 11.7% |
| 25 | 5 | 5.3% |
| 30 | 1 | 1.1% |
| 40 | 1 | 1.1% |

## Year-by-year statistics

| Year | Scored / scheduled | Mean | Median | Max | Max evaluation | Months ≥20 | Months ≥30 |
|---|---:|---:|---:|---:|---|---:|---:|
| 2019 | 12/12 | 15.43 | 14.91 | 29.22 | 2019-09-13 | 2 | 0 |
| 2020 | 11/12 | 12.87 | 10.40 | 26.42 | 2020-03-13 | 2 | 0 |
| 2021 | 12/12 | 4.75 | 3.56 | 10.04 | 2021-11-12 | 0 | 0 |
| 2022 | 12/12 | 15.10 | 13.76 | 23.91 | 2022-07-08 | 3 | 0 |
| 2023 | 12/12 | 9.88 | 9.41 | 14.61 | 2023-07-14 | 0 | 0 |
| 2024 | 12/12 | 9.82 | 9.03 | 16.94 | 2024-10-11 | 0 | 0 |
| 2025 | 12/12 | 15.15 | 10.35 | 42.44 | 2025-11-14 | 4 | 1 |
| 2026 | 11/11 | 10.92 | 10.52 | 16.85 | 2026-02-13 | 0 | 0 |

## Ten highest-scoring monthly evaluations

| Evaluation | Composite | Reserve-only | ≥50 factors | Weighted breadth | Funding | System | Repo |
|---|---:|---:|---:|---:|---:|---:|---:|
| 2025-11-14 | 42.44 | 40.96 | 3 | 50% | 85.00 | 80.43 | 54.75 |
| 2025-09-12 | 29.49 | 31.21 | 1 | 20% | 62.50 | 49.19 | 42.30 |
| 2019-09-13 | 29.22 | 33.51 | 1 | 20% | 56.25 | 28.18 | 38.10 |
| 2020-03-13 | 26.42 | 26.42 | 1 | 20% | 75.93 | 0.00 | 27.90 |
| 2025-10-10 | 26.01 | 23.41 | 1 | 15% | 25.00 | 84.18 | 32.40 |
| 2022-07-08 | 23.91 | 25.75 | 2 | 25% | 2.73 | 57.01 | 20.70 |
| 2020-07-10 | 22.48 | 16.58 | 2 | 22% | 10.22 | 63.43 | 19.35 |
| 2022-10-14 | 21.99 | 25.86 | 1 | 10% | 2.96 | 32.32 | 26.85 |
| 2022-05-13 | 21.25 | 21.34 | 1 | 15% | 0.00 | 92.60 | 7.20 |
| 2019-05-10 | 20.95 | 20.47 | 1 | 15% | 25.00 | 64.64 | 33.30 |

## Breadth of elevated factor scores

| Factors scoring ≥50 | Months | Share of complete months |
|---|---:|---:|
| 0 | 70 | 74.5% |
| 1 | 20 | 21.3% |
| 2 | 3 | 3.2% |
| 3 | 1 | 1.1% |

## Sensitivity to System Liquidity proxy

- Mean alternative-minus-existing composite difference: **-0.15 points**.
- Mean absolute difference: **1.56 points**.
- Largest absolute difference: **6.22 points** on **2023-03-10**.
- Pearson correlation across matched months: **0.949**.

## Persistence at monthly sampling frequency

A run is consecutive *calendar months* with full coverage and a score at or above the indicated exploratory level. Missing months terminate a run.

| Level | Longest run | Start | End |
|---|---:|---|---|
| 15 | 4 | 2022-04 | 2022-07 |
| 20 | 4 | 2025-09 | 2025-12 |
| 30 | 1 | 2025-11 | 2025-11 |
| 40 | 1 | 2025-11 | 2025-11 |

## Missing or incomplete monthly evaluations

- **2020-04-10** — coverage 93%; global_dollar_funding_error: RuntimeError: No vintage observations found for fima_repo on 2020-04-09.

## Interpretation and safeguards

- Monthly sampling is useful for estimating ordinary score distributions, **not** for measuring the worst day of a crisis. Use the separate historical stress-event replays to validate detection, breadth, and recovery.
- Market regimes are not balanced across time; high percentiles from this dataset describe a *sample distribution*, not the probability of a systemic crisis.
- Calendar-day and weekday freshness checks do not by themselves establish true historical publication-time availability. Non-ALFRED histories and early ON RRP observations still require a point-in-time audit.
- Inspect score composition and breadth before adopting final severity bands; do not infer broad systemic distress from a high System Liquidity percentile alone.
