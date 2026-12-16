"""Resolve historical FRED units into catalog storage units."""

import re


UNIT_ALIASES = {
    "billionsofdollars": "usd_billions",
    "millionsofdollars": "usd_millions",
    "usd": "usd_dollars",
    "usddollars": "usd_dollars",
    "dollarsofusd": "usd_dollars",
    "usdollars": "usd_dollars",
    "dollars": "usd_dollars",
    "usdmillions": "usd_millions",
    "millionsofusdollars": "usd_millions",
    "usdbillions": "usd_billions",
    "billionsofusdollars": "usd_billions",
    "percent": "percent",
}


def canonical_unit(units: str) -> str:
    """Recognize supported unit labels; reject unknown units."""

    key = re.sub(r"[^a-z]", "", units.lower())

    if key not in UNIT_ALIASES:
        raise ValueError(
            f"Unsupported FRED unit: {units!r}"
        )

    return UNIT_ALIASES[key]


def resolve_vintage_transform(
    source_units: str,
    target_units: str,
) -> str | None:
    """Select a transform using vintage-specific source units."""

    source = canonical_unit(source_units)
    target = canonical_unit(target_units)

    if source == target:
        return None

    if source == "usd_millions" and target == "usd_billions":
        return "millions_to_billions"

    if source == "usd_dollars" and target == "usd_billions":
        return "dollars_to_billions"

    raise ValueError(
        f"Unsupported vintage conversion: "
        f"{source_units!r} -> {target_units!r}"
    )
