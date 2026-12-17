"""H.8 revision sensitivity research."""

import json
import hashlib
import pandas as pd

from pathlib import Path
from decimal import Decimal
from datetime import date, timedelta

from backend.scoring.factors import score_bank_funding

EVIDENCE = Path(
    "data/bank_funding_evidence_20261217T194226Z.json"
)

assert hashlib.sha256(EVIDENCE.read_bytes()).hexdigest() == (
    "a31f3f67ef61d5c5589ef1ed0df762700"
    "bac0ba7a8d2a3b991adde8e07201f91"
)

evidence = json.loads(EVIDENCE.read_bytes())

PRIMARY = "fed_primary_credit"
SMALL = "bank_deposits_small"
LARGE = "bank_deposits_large"
TIME = "bank_large_time_deposits_small"

symbols = [SMALL, LARGE, TIME]

audit = pd.read_csv(
    "reports/bank_funding_source_audit.csv"
)

audit["observation_date"] = pd.to_datetime(
    audit["observation_date"]
)

print("=== H.8 REVISION MAGNITUDES ===")

for symbol in symbols:

    sub = audit.loc[
        audit["symbol"] == symbol
    ].dropna(
        subset=["local_billions", "source_billions"]
    ).copy()

    sub["difference_bn"] = (
        sub["source_billions"]
        - sub["local_billions"]
    )

    sub["difference_pct"] = (
        100 * sub["difference_bn"]
        / sub["local_billions"]
    )

    for label, sample in [
        ("Full history", sub),
        ("Since 2019", sub.loc[
            sub["observation_date"] >= "2019-01-01"
        ]),
        ("Last 52 observations", sub.tail(52)),
        ("Last 14 observations", sub.tail(14)),
    ]:

        print("\n", symbol, label)
        print("Observations:", len(sample))

        for field in [
            "difference_bn",
            "difference_pct",
        ]:

            v = sample[field].dropna()

            print(
                field,
                "mean=", round(v.mean(), 6),
                "mean_abs=", round(v.abs().mean(), 6),
                "p95_abs=", round(v.abs().quantile(.95), 6),
                "max_abs=", round(v.abs().max(), 6),
            )

    print("\nLatest 14 observations:")

    print(sub[[
        "observation_date",
        "local_billions",
        "source_billions",
        "difference_bn",
        "difference_pct",
    ]].tail(14).to_string(index=False))


def load(symbol, model):

    item = evidence["latest"][symbol]

    if model == "D":

        return {
            date.fromisoformat(d): Decimal(str(v))
            for d, v in item["local_values"].items()
        }

    result = {}

    for row in item["payload"]["observations"]:

        if row["value"] == ".":
            continue

        value = Decimal(row["value"])

        if symbol == PRIMARY:
            value /= Decimal("1000")

        result[date.fromisoformat(row["date"])] = value

    return result


histories = {
    model: {
        symbol: load(symbol, model)
        for symbol in [PRIMARY, *symbols]
    }
    for model in ("D", "E")
}


def change(series, anchor, weeks):

    prior = anchor - timedelta(weeks=weeks)

    assert anchor in series
    assert prior in series
    assert series[prior] > 0

    return float(
        (series[anchor] / series[prior] - 1) * 100
    )


def severity(primary, small, relative):

    if primary >= .75:
        return "Critical"

    if primary >= .50 or (
        primary >= .25
        and (small <= -1 or relative <= -2.5)
    ):
        return "Warning"

    if primary >= .10 or (
        small <= -2 and relative <= -1.5
    ):
        return "Watch"

    return "Normal"


def calculate(data, primary_value, anchor):

    small = data[SMALL]
    large = data[LARGE]
    td = data[TIME]

    sv = small[anchor]
    lv = large[anchor]

    ratio = float(
        primary_value / (sv + lv) * 100
    )

    s4 = change(small, anchor, 4)
    l4 = change(large, anchor, 4)

    s13 = change(small, anchor, 13)
    l13 = change(large, anchor, 13)

    migration = s4 - l4

    primary_score = score_bank_funding(
        ratio, 0, 0
    )

    score = score_bank_funding(
        ratio, s4, migration
    )

    return {
        "small_deposits_bn": float(sv),
        "large_deposits_bn": float(lv),
        "primary_ratio_pct": ratio,
        "small_4w_pct": s4,
        "large_4w_pct": l4,
        "small_13w_pct": s13,
        "large_13w_pct": l13,
        "relative_4w_pp": migration,
        "time_deposits_4w_pct": change(td, anchor, 4),
        "primary_only_score": primary_score,
        "deposit_increment": score-primary_score,
        "score": score,
        "severity": severity(ratio, s4, migration),
    }


print("\n=== MATCHED-DATE MONTHLY SENSITIVITY ===")

baseline = pd.read_csv(
    "reports/bank_funding_vintage_audit.csv"
)

assert len(baseline) == 95
assert (baseline["status"] == "calculated").all()

results = []

for _, row in baseline.iterrows():

    anchor = date.fromisoformat(
        row["C_deposit_date"]
    )

    pv = Decimal(str(row["C_primary_billions"]))

    result = {
        "evaluation_date": row["evaluation_date"],
        "primary_date": row["C_primary_date"],
        "deposit_date": str(anchor),
        "C_score": row["C_score"],
        "C_severity": row["C_severity"],
        "C_small_4w_pct": row["C_small_4w_pct"],
        "C_large_4w_pct": row["C_large_4w_pct"],
        "C_relative_4w_pp": row["C_relative_4w_pp"],
        "C_primary_ratio_pct": row["C_primary_ratio_pct"],
    }

    for model in ("D", "E"):

        values = calculate(
            histories[model],
            pv,
            anchor,
        )

        result.update({
            f"{model}_{k}": v
            for k, v in values.items()
        })

    result["D_minus_C"] = (
        result["D_score"] - result["C_score"]
    )

    result["E_minus_C"] = (
        result["E_score"] - result["C_score"]
    )

    result["E_minus_D"] = (
        result["E_score"] - result["D_score"]
    )

    result["E_minus_D_composite_effect"] = (
        .10 * result["E_minus_D"]
    )

    result["research_only"] = True

    results.append(result)

x = pd.DataFrame(results)

for field in [
    "D_minus_C",
    "E_minus_C",
    "E_minus_D",
]:

    v = x[field]

    print(
        field,
        "mean_abs=", v.abs().mean(),
        "max_abs=", v.abs().max(),
        "changes_above_0.01=", (v.abs() > .01).sum(),
    )

print("\n=== CLASSIFICATION CHANGES ===")

for a, b in [("C", "D"), ("C", "E"), ("D", "E")]:

    changed = x[
        x[f"{a}_severity"] != x[f"{b}_severity"]
    ]

    print(a, "vs", b, "changes:", len(changed))

    print(changed[[
        "evaluation_date",
        f"{a}_score",
        f"{b}_score",
        f"{a}_severity",
        f"{b}_severity",
    ]].to_string(index=False))

print("\n=== LARGEST LOCAL VS SOURCE SCORE DIFFERENCES ===")

largest = x.loc[
    x["E_minus_D"].abs().nlargest(15).index
]

print(largest[[
    "evaluation_date",
    "C_score",
    "D_score",
    "E_score",
    "E_minus_D",
    "D_small_4w_pct",
    "E_small_4w_pct",
    "D_relative_4w_pp",
    "E_relative_4w_pp",
]].round(5).to_string(index=False))


print("\n=== LATEST MATCHED-DATE DIAGNOSTICS ===")

common = set.intersection(*[
    set(histories[model][symbol])
    for model in ("D", "E")
    for symbol in symbols
])

anchor = max(common)

primary_common = (
    set(histories["D"][PRIMARY])
    & set(histories["E"][PRIMARY])
)

primary_date = max(primary_common)

pv = histories["E"][PRIMARY][primary_date]

print("Primary credit date:", primary_date)
print("Primary credit billions:", pv)
print("Deposit observation date:", anchor)

live = {}

for model in ("D", "E"):

    live[model] = calculate(
        histories[model],
        pv,
        anchor,
    )

comparison = pd.DataFrame(live)

print(comparison.to_string())

print(
    "Latest factor score difference:",
    live["E"]["score"] - live["D"]["score"],
)

print(
    "Latest composite effect:",
    .10 * (
        live["E"]["score"] - live["D"]["score"]
    ),
)

out = Path(
    "reports/bank_funding_revision_sensitivity.csv"
)

x.to_csv(out, index=False)

print("\nReport:", out)

print("SHA256:", hashlib.sha256(
    out.read_bytes()
).hexdigest())

print("Database writes: NONE")
print("Production changes: NONE")
