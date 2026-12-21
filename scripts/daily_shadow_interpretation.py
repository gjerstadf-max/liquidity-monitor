"""Store a daily shadow run and optionally interpret its evidence."""

import argparse
import hashlib
import json
import os

from pathlib import Path
from datetime import date, timedelta

from dotenv import dotenv_values

from sqlalchemy import create_engine

from backend.services.shadow_assessment_store import (
    initialize,
    save_run,
    claim_interpretation,
    get_interpretation,
    finish_interpretation,
)

from backend.research.liquidity_evidence_shadow import (
    build_evidence,
)

from backend.commentary.liquidity_interpreter_v2 import (
    prepare_packet,
    validate_result,
    output_schema,
    interpret_liquidity_v2,
    sha_json,
)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument("source", type=Path)
    parser.add_argument("--expected-sha", required=True)
    parser.add_argument("--call", action="store_true")

    args = parser.parse_args()

    fingerprint = sha(args.source)

    assert fingerprint == args.expected_sha

    payload = json.loads(args.source.read_text())
    assessment = payload["assessment"]

    day = assessment["assessment_date"]
    version = assessment["version"]

    auction_path = Path(payload["auction_evidence"])

    assert sha(auction_path) == payload[
        "auction_evidence_sha256"
    ]

    from backend.services.shadow_runtime import (
        configured_engine,
        cloud_mode,
        restore_archive,
    )

    archive = payload.get("source_archive")

    if archive is not None:

        auction_bytes = restore_archive(
            archive["treasury_auctions"]
        )

        assert hashlib.sha256(
            auction_bytes
        ).hexdigest() == payload[
            "auction_evidence_sha256"
        ]

        restore_archive(
            archive["observations"]["archive"]
        )

        print("Durable source evidence verified.")

    elif cloud_mode():

        raise RuntimeError(
            "Cloud assessment requires durable source evidence"
        )

    engine = configured_engine()

    print("Database backend:", engine.url.get_backend_name())

    initialize(engine)

    inserted = save_run(engine, fingerprint, payload)

    print("Quantitative assessment stored:", inserted)
    print("Assessment:", day)
    print("Composite:", assessment["score"])
    print("Coverage:", assessment["coverage"])

    if not (
        assessment["complete"]
        and payload["collection_complete"]
    ):
        print("Incomplete assessment. AI withheld.")
        return 2

    existing = get_interpretation(engine, day, version)

    if existing is not None:

        print("Existing interpretation:", existing["status"])
        print("Additional AI calls: NONE")
        return 0 if existing["status"] == "complete" else 2

    from backend.research.daily_shadow_context import (
        build_daily_context,
    )

    context = build_daily_context(engine, assessment)

    packet = prepare_packet(context)
    schema = output_schema(packet)
    input_hash = sha_json(packet)

    evidence = {
        "context": context,
        "packet": packet,
        "schema": schema,
    }

    print("\n=== AI INPUT ===")
    print("Evidence entries:", len(packet["evidence"]))
    print("Input SHA256:", input_hash)
    print("Vulnerability:", context["vulnerability_diagnostics"])
    print(
        "Historical comparison:",
        context["historical_context"]["status"],
    )

    output = Path(
        f"reports/liquidity_ai_daily_{day}_{input_hash[:12]}.json"
    )

    if not output.exists():

        with output.open("x") as f:
            json.dump(evidence, f, indent=2, allow_nan=False)

    print("AI evidence:", output)

    if not args.call:

        print("DRY RUN: PASS")
        print("AI calls: NONE")
        return 0

    if not os.environ.get("OPENAI_API_KEY"):

        for path in (
            Path.cwd() / ".env",
            Path.home() / "liquidity-monitor" / ".env",
        ):

            if path.is_file():

                key = dotenv_values(path).get("OPENAI_API_KEY")

                if key:
                    os.environ["OPENAI_API_KEY"] = key
                    break

    assert os.environ.get("OPENAI_API_KEY")

    from openai import OpenAI

    client = OpenAI(max_retries=0)

    claimed = claim_interpretation(
        engine, day, version,
        fingerprint, input_hash, evidence,
    )

    if not claimed:
        print("AI execution already claimed.")
        print("Additional AI calls: NONE")
        return 2

    try:

        response = interpret_liquidity_v2(
            context,
            client=client,
            model="gpt-5.6-terra",
        )

        assert response["input_sha256"] == input_hash

        result = response["interpretation"]

        validate_result(result, packet)

        assert not response["fallback_used"]

    except Exception as exc:

        finish_interpretation(
            engine, day, version, input_hash,
            error=type(exc).__name__,
        )

        raise

    finish_interpretation(
        engine, day, version, input_hash,
        response=response,
    )

    print("\n=== AI INTERPRETATION ===")
    print(json.dumps(result, indent=2))

    print("\nAI RESPONSE STORED: PASS")
    print("Response ID:", response["response_id"])
    print("Production changes: NONE")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
