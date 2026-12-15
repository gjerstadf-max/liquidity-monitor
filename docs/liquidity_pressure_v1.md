# Liquidity Pressure Score v1 — shadow calibration

**Version:** `liquidity-pressure-v1.0-shadow`
**Status:** Development / shadow testing only. The existing Cloud Run funding/system verdict remains authoritative and unchanged. Historical replay results have not yet passed a full publication-time and revision audit.

## Existing eight-factor composite (unchanged)

| Factor | Weight |
|---|---:|
| Funding Conditions | 20% |
| System Liquidity | 15% |
| Repo Market Pressure | 15% |
| Treasury Intermediation | 15% |
| Treasury Market Activity | 10% |
| Commercial Paper | 8% |
| Bank Funding | 10% |
| Global Dollar Funding | 7% |

## Shadow classification

- **Normal:** score < 15.
- **Watch:** 15 <= score < 25.
- **Stressed:** score >= 25.
- **Unavailable:** incomplete coverage or absent composite; do not rescale or impute missing factor scores.

## Diagnostic overlays (no category overrides)

- **Acute market-channel:** Funding Conditions, Repo Market Pressure, Treasury Intermediation, or Bank Funding severity >= 80. Other market factors such as Commercial Paper and Treasury Market Activity remain visible, but are not part of the specific v1 acute-channel list; this is a policy choice to revisit.
- **Multi-Factor Pressure:** >= 3 factors severity >= 50 **and** sum of their pre-existing factor weights >= 30%. Related rate and stock channels are correlated; this must not be labeled 'broad systemic crisis'.
- **Severe Liquidity-Stock Pressure:** System Liquidity severity >= 80. Relative rank does not independently establish reserve scarcity.
- **Extraordinary Dollar Liquidity Support:** Global Dollar Funding severity >= 80. Reflects outstanding swap/FIMA facility usage, not necessarily worsening funding conditions. An optional direction indicator compares available consecutive weekly stocks (increasing/decreasing/unchanged).

## Calibration evidence and limitations

- 94 of 95 regular second-Friday monthly replays from Jan 2019 through Nov 2026 had complete factor coverage. One (2020-04-10) has an initial FIMA ALFRED-vintage boundary.
- Preliminary composite percentiles: P50 10.36; P75 15.04; P90 20.69; P95 24.64; P99 30.40.
- At 15/25, among 94 observations: Normal 70, Watch 19, Stressed 5.
- Replacing the original net-liquidity proxy (reserves + ON RRP - TGA) with reserves alone changes classifications in 8/94 observations. The alternate proxy remains research-only.
- Commercial Paper uses a **provisional six-weekday freshness rule** (weekends excluded but market holidays not yet), with AA and A2/P2 rates matched on identical market dates. The rate calculation and factor weight are unchanged.
- Monthly observations characterize the distribution but miss intramonth acute stress (e.g., March 2023 and November 2026). Stress-event replays are separate validation cases, not added to the monthly percentile population.
- Current historical replay is not guaranteed to reconstruct every non-ALFRED publication time or later revision. Treat all percentiles as provisional. Do not present categories as crisis probabilities.

## Integration boundary

`backend/scoring/calibration_v1.py` is intentionally independent of the scoring loader and frontend. Call `assess_pressure_v1(report)` **after** the existing `calculate_pressure_score()` returns. The returned `PressureV1Assessment.to_dict()` can be added under a new field such as `liquidity_pressure_v1_shadow` in the development API. Do **not** overwrite the existing funding/system verdict or make this overlay a gating production risk signal without further validation.

Use `scripts/validate_pressure_v1.py` to verify five historical cases against the worktree's local SQLite snapshots before connecting it to the API or dashboard. Then inspect the exact API response schema and frontend code to choose the integration point; do not assume a pre-existing endpoint or response key.
