"""Controlled historical evaluation of the V2 interpreter."""

import argparse
import hashlib
import json

from collections import Counter
from copy import deepcopy
from pathlib import Path

from backend.commentary.liquidity_interpreter_v2 import (
    DIMENSIONS,
    prepare_packet,
    output_schema,
    validate_result,
    interpret_liquidity_v2,
)

SOURCE = Path(
    "reports/historical_liquidity_ai_replay_inputs.jsonl"
)

EXPECTED_SHA = (
    "4231758143b86f551a0c7c44326a2c3be"
    "0aa79163beaae4dc6773b52bffeda3a"
)

PILOT_DATES = [
    "2019-08-30",
    "2023-03-17",
    "2025-08-15",
    "2026-11-13",
]


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--call",
        action="store_true",
        help="Explicitly authorize OpenAI API calls",
    )

    parser.add_argument(
        "--dates",
        nargs="+",
        default=PILOT_DATES,
    )

    parser.add_argument("--model", default=None)

    parser.add_argument(
        "--output",
        default="reports/liquidity_ai_v2_pilot.jsonl",
    )

    args = parser.parse_args()

    actual_sha = hashlib.sha256(
        SOURCE.read_bytes()
    ).hexdigest()

    assert actual_sha == EXPECTED_SHA

    contexts = {
        row["assessment_date"]: row
        for row in (
            json.loads(line)
            for line in SOURCE.read_text().splitlines()
            if line.strip()
        )
    }

    assert len(contexts) == 410

    assert len(args.dates) == len(set(args.dates))
    assert set(args.dates) <= set(contexts)

    print("=== V2 INPUT VALIDATION ===")

    packets = {
        day: prepare_packet(context)
        for day, context in contexts.items()
    }

    for packet in packets.values():

        schema = output_schema(packet)

        json.dumps(schema, allow_nan=False)
        json.dumps(packet, allow_nan=False)

    print("Validated evidence packets:", len(packets))

    print("\n=== HISTORICAL CONTEXT COVERAGE ===")

    print(Counter(
        context["historical_context"]["status"]
        for context in contexts.values()
    ))

    # Test the output contract without calling OpenAI.

    packet = packets[args.dates[0]]

    section = {
        "comment": "Synthetic validation test.",
        "evidence_refs": ["quality"],
    }

    sample = {
        "headline": "Synthetic test",
        "overall_comment": [
            "First test paragraph.",
            "Second test paragraph.",
        ],
        "historical_interpretation": deepcopy(section),
        "data_quality_comment": deepcopy(section),
        "what_to_watch": [],
    }

    for name in DIMENSIONS:

        sample[name] = {
            **deepcopy(section),
            "status": "insufficient_evidence",
        }

    validate_result(sample, packet)

    invalid = deepcopy(sample)

    invalid["current_market_functioning"][
        "evidence_refs"
    ] = ["nonexistent_evidence"]

    try:
        validate_result(invalid, packet)

    except ValueError:
        print("Invalid evidence reference test: PASSED")

    else:
        raise AssertionError(
            "Invalid evidence reference was accepted"
        )

    print("Valid response contract test: PASSED")

    print("\n=== SELECTED EVALUATION CASES ===")

    for day in args.dates:

        context = contexts[day]

        current = context["current_assessment"]
        historical = context["historical_context"]

        print(
            day,
            "composite:", current["composite"],
            "context:", historical["status"],
            "evidence groups:",
            len(packets[day]["evidence"]),
        )

    if not args.call:

        print("\nDry run complete.")
        print("AI calls: NONE")
        print("Database writes: NONE")
        print("Production changes: NONE")

        return

    # API calls occur only when explicitly requested.

    from dotenv import load_dotenv
    from openai import OpenAI

    load_dotenv(".env", override=False)

    client = OpenAI()

    path = Path(args.output)

    print("\n=== V2 SHADOW AI EVALUATION ===")
    print("Requested API calls:", len(args.dates))

    failures = 0

    # Exclusive creation avoids overwriting a prior experiment.

    with path.open("x") as out:

        for day in args.dates:

            print("\n" + "=" * 70)
            print("Assessment:", day)
            print("=" * 70)

            try:

                result = interpret_liquidity_v2(
                    contexts[day],
                    client=client,
                    model=args.model,
                )

                result["status"] = "success"

            except Exception as exc:

                failures += 1

                result = {
                    "assessment_date": day,
                    "status": "failed",
                    "error_type": type(exc).__name__,
                    "http_status": getattr(
                        exc, "status_code", None
                    ),
                    "research_only": True,
                }

            out.write(
                json.dumps(result, allow_nan=False) + "\n"
            )

            out.flush()

            print(json.dumps(
                result,
                indent=2,
                allow_nan=False,
            ))

    print("\n=== EVALUATION COMPLETE ===")
    print("Output:", path)
    print("Successful:", len(args.dates)-failures)
    print("Failed:", failures)
    print("Database writes: NONE")
    print("Production changes: NONE")

    if failures:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
